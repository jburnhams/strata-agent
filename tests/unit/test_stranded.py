"""A run waiting on a spent plan goes back to the queue or keeps its lease, and a stuck one is reported (run-spec §3f)."""

import datetime
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from strataagent import engine, llm, store, worker
from strataagent.models import AgentRun
from strataagent.tools import ToolGroup, make_complete_tool


class Waiting:
    """A client that finds no allowance `times` times, as `acp.AcpLlmClient` does before each sleep, then answers."""

    def __init__(self, times: int = 1, seen: Callable[[], None] = lambda: None) -> None:
        self.times = times
        self.seen = seen
        self.calls = 0

    def answers_now(self, model: str) -> bool:
        return True

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.calls += 1
        while self.times:
            self.times -= 1
            assert req.on_wait is not None
            req.on_wait("allowance", 600)
            self.seen()
        return llm.LlmResponse(text="done", resolved_model="m")

    def submit_async(self, req: llm.LlmRequest) -> int:
        raise AssertionError("answers now")

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        raise AssertionError("answers now")


def _run(s: Session) -> AgentRun:
    return engine.create_run(s, engine.RunSpec(system_prompt="s", prompt="p", model="m"))


def _old(hours: float = 2) -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=hours)


def test_the_worker_puts_a_run_with_no_allowance_back_in_the_queue(db_session: Session) -> None:
    run = _run(db_session)
    client = Waiting()
    worker.tick(db_session, llm_client=client, tools_for_run=lambda _: ToolGroup([]))
    db_session.refresh(run)
    assert (run.status, run.lease_token) == ("queued", None)
    assert run.waiting_since is not None
    assert run.not_before is not None
    assert worker.tick(db_session, llm_client=client, tools_for_run=lambda _: ToolGroup([])) == []  # not due yet

    run.not_before = _old()
    db_session.commit()
    worker.tick(db_session, llm_client=client, tools_for_run=lambda _: ToolGroup([]))
    db_session.refresh(run)
    assert (run.status, run.waiting_since, run.not_before) == ("done", None, None)


def test_a_run_waited_on_inline_keeps_its_lease(db_session: Session) -> None:
    run = _run(db_session)
    leases: list[datetime.datetime] = []

    def seen() -> None:
        db_session.refresh(run)
        assert run.status == "running"
        assert run.waiting_since is not None
        assert run.lease_until is not None
        assert not engine.lease_expired(run)
        leases.append(run.lease_until)

    done = engine.drive_run(db_session, run.id, llm_client=Waiting(2, seen), tools=ToolGroup([]))
    assert done.status == "done"
    assert len(leases) == 2
    assert leases[1] >= leases[0]


def test_a_running_run_nobody_holds_is_taken_over(db_session: Session) -> None:
    run = _run(db_session)
    run.status, run.lease_until = "running", _old()  # its driver died between turns
    db_session.commit()
    worker.tick(db_session, llm_client=Waiting(0), tools_for_run=lambda _: ToolGroup([]))
    db_session.refresh(run)
    assert run.status == "done"


def test_stranded_runs_are_the_ones_not_moving(db_session: Session) -> None:
    unstarted, waiting, lapsed, fresh = (_run(db_session) for _ in range(4))
    unstarted.created = _old()
    waiting.waiting_since = _old()
    lapsed.status, lapsed.lease_token, lapsed.lease_until = "running", "t", _old(1)
    db_session.commit()
    found = {r.id: r.reason for r in store.stranded_runs(db_session, 3600)}
    assert found == {unstarted.id: "not_started", waiting.id: "waiting_allowance", lapsed.id: "lapsed_lease"}
    assert fresh.id not in found


def test_the_stranded_list_is_served(client: TestClient) -> None:
    assert client.get("/api/runs/stranded").json() == []


def test_a_stalled_run_whose_tools_the_worker_lacks_is_listed_not_taken(db_session: Session) -> None:
    parent, child = _run(db_session), _run(db_session)
    parent.status = "done"
    child.parent_run_id = parent.id
    child.status, child.lease_until = "running", _old()
    db_session.commit()
    worker.tick(db_session, llm_client=Waiting(0), tools_for_run=lambda _: ToolGroup([]))
    db_session.refresh(child)
    assert child.status == "running"
    assert [(r.id, r.reason) for r in store.stranded_runs(db_session, 3600)] == [(child.id, "lapsed_lease")]


def test_a_step_request_before_the_retry_time_waits(db_session: Session) -> None:
    run = _run(db_session)
    run.not_before = _old(-1)
    db_session.commit()
    worker.step_one(db_session, run.id, llm_client=Waiting(0), tools_for_run=lambda _: ToolGroup([]))
    db_session.refresh(run)
    assert (run.status, run.turns) == ("queued", 0)


def test_a_renewed_lease_is_not_taken_over(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _run(db_session)
    run.status, run.lease_token, run.lease_until = "running", "t", _old(-1)
    db_session.commit()
    monkeypatch.setattr(engine, "lease_expired", lambda _: True)  # as read just before the holder renewed it
    with pytest.raises(engine.RunClaimLost):
        engine.step_run(db_session, run.id, llm_client=Waiting(0), tools=ToolGroup([]))


def test_a_deferred_final_turn_is_still_to_be_taken(db_session: Session) -> None:
    spec = engine.RunSpec(
        system_prompt="s", initial_user_message="p", model="m", budgets=engine.RunBudgets(max_turns=0)
    )
    run = engine.create_run(db_session, spec)
    tools = ToolGroup([make_complete_tool()])
    client = Waiting(1)
    engine.drive_run(db_session, run.id, llm_client=client, tools=tools, may_defer=True)
    db_session.refresh(run)
    assert run.status == "queued"
    assert not json.loads(run.state_json).get("final_turn_steered")
    done = engine.drive_run(db_session, run.id, llm_client=client, tools=tools, may_defer=True)
    assert client.calls == 2
    assert done.turns == 1


def test_a_threshold_too_large_to_subtract_is_refused(client: TestClient) -> None:
    assert client.put("/api/settings", json={"stranded_after_s": "1e14"}).status_code >= 400
    assert client.get("/api/runs/stranded").status_code == 200


def test_a_run_left_in_the_middle_of_a_turn_is_listed_not_taken(db_session: Session) -> None:
    run = _run(db_session)
    run.status, run.updated = "running", _old()  # a tool's own commit: no deadline, its driver may still be in it
    db_session.commit()
    worker.tick(db_session, llm_client=Waiting(0), tools_for_run=lambda _: ToolGroup([]))
    db_session.refresh(run)
    assert (run.status, run.turns) == ("running", 0)
    assert [r.id for r in store.stranded_runs(db_session, 3600)] == [run.id]


def test_a_run_between_turns_carries_a_deadline(db_session: Session) -> None:
    run = _run(db_session)
    tools = ToolGroup([make_complete_tool()])
    stepped = engine.step_run(db_session, run.id, llm_client=Waiting(0), tools=tools)
    db_session.refresh(stepped)
    assert stepped.status == "running"
    assert stepped.lease_token is None
    assert stepped.lease_until is not None


def test_the_deadline_is_written_by_the_commit_that_ends_the_step(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Written afterwards, another driver could start a turn in the gap and have the deadline put on it.
    run = _run(db_session)
    seen: list[tuple[str, bool]] = []
    real = db_session.commit

    def commit() -> None:
        seen.append((run.status, run.lease_token is None and run.lease_until is None))
        real()

    monkeypatch.setattr(db_session, "commit", commit)
    engine.step_run(db_session, run.id, llm_client=Waiting(0), tools=ToolGroup([make_complete_tool()]))
    assert ("running", True) not in seen


def test_a_slot_that_starts_late_leaves_a_run_whose_driver_came_back(db_session: Session) -> None:
    run = _run(db_session)
    run.status, run.lease_until = "running", _old()  # what the queue scan saw
    db_session.commit()

    def tools(row: AgentRun) -> ToolGroup:  # before the slot claims, the driver starts a turn and a tool of its commits
        row.lease_until = None
        db_session.commit()
        return ToolGroup([])

    client = Waiting(0)
    worker.step_one(db_session, run.id, llm_client=client, tools_for_run=tools)
    assert client.calls == 0


def test_a_driver_that_comes_back_after_a_takeover_stops(db_session: Session) -> None:
    run = _run(db_session)
    tools = ToolGroup([make_complete_tool()])
    claim = engine.Claim()
    engine.step_run(db_session, run.id, llm_client=Waiting(0), tools=tools, claim=claim)  # then it pauses
    with Session(db_session.get_bind()) as other:
        taker = other.get_one(AgentRun, run.id)
        taker.lease_until = _old()
        other.commit()
        engine.step_run(other, run.id, llm_client=Waiting(0), tools=tools, takeover=True)
        taker = other.get_one(AgentRun, run.id)
        taker.lease_until = None  # the taker is now in a turn whose tool has committed
        other.commit()
    db_session.rollback()  # it reads the run as it now is, so only its claim count can stop it
    client = Waiting(0)
    with pytest.raises(engine.RunClaimLost):
        engine.step_run(db_session, run.id, llm_client=client, tools=tools, claim=claim)
    assert client.calls == 0


def test_a_sub_agent_that_died_in_a_model_call_is_not_taken_either(db_session: Session) -> None:
    parent, child = _run(db_session), _run(db_session)
    parent.status = "done"
    child.parent_run_id = parent.id
    child.status, child.lease_token, child.lease_until = "running", "t", _old()
    db_session.commit()
    client = Waiting(0)
    worker.tick(db_session, llm_client=client, tools_for_run=lambda _: ToolGroup([]))
    assert client.calls == 0
    assert [(r.id, r.reason) for r in store.stranded_runs(db_session, 3600)] == [(child.id, "lapsed_lease")]


def test_only_the_engine_steps_a_run_by_hand() -> None:
    # A loop of its own over `step_run` carries no claim from step to step, so it could resume a run taken from it.
    root = Path(engine.__file__).parent
    assert [
        p.name for p in root.rglob("*.py") if p.name != "engine.py" and "step_run(" in p.read_text(encoding="utf-8")
    ] == []


def test_a_driver_is_fenced_from_its_first_step_even_one_that_claims_nothing(db_session: Session) -> None:
    run = _run(db_session)
    run.status, run.claims = "waiting_human", 3  # as a parked run: the step that resumes it does not claim
    db_session.commit()
    claim = engine.Claim()
    engine.step_run(db_session, run.id, llm_client=Waiting(0), tools=ToolGroup([]), claim=claim)
    assert claim.number == 3
