"""A run waiting on a spent plan goes back to the queue or keeps its lease, and a stuck one is reported (run-spec §3f)."""

import datetime
from collections.abc import Callable

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from strataagent import engine, llm, store, worker
from strataagent.models import AgentRun
from strataagent.tools import ToolGroup


class Waiting:
    """A client that finds no allowance `times` times, as `acp.AcpLlmClient` does before each sleep, then answers."""

    def __init__(self, times: int = 1, seen: Callable[[], None] = lambda: None) -> None:
        self.times = times
        self.seen = seen

    def answers_now(self, model: str) -> bool:
        return True

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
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
    run.status, run.updated = "running", _old()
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
