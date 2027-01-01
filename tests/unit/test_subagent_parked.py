"""A sub-agent that finds no plan allowance goes back to the queue, and its parent waits for it (run-spec §3f)."""

import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import engine, llm, worker
from strataagent.builtins import make_complete_tool, make_spawn_subagent_tool
from strataagent.models import AgentRun
from strataagent.tools import ToolGroup
from tests.unit.test_engine import FakeLlm


class SpentChild(FakeLlm):
    """Finds no allowance on the second call (the sub-agent's first), as `acp.AcpLlmClient` does before each sleep."""

    calls = 0
    settled: list[tuple[int, bool, int]]

    def settle(self, run_id: int, messages: list[dict[str, Any]], *, over: bool) -> llm.LlmUsage | None:
        """As `acp.AcpLlmClient.settle`: told what the last turn's calls answered."""
        self.settled.append((run_id, over, sum(m.get("role") == "tool" for m in messages)))
        return None

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.calls += 1
        if self.calls == 2:
            assert req.on_wait is not None
            req.on_wait("allowance", 600)
        return super().complete(req)


def answer(name: str, arguments: dict[str, object], call: str) -> llm.LlmResponse:
    return llm.LlmResponse(
        text="", tool_calls=[llm.LlmToolCall(id=call, name=name, arguments=arguments)], stop_reason="tool_use"
    )


def done(call: str) -> llm.LlmResponse:
    return answer("Complete", {"status": "done", "summary": "ok"}, call)


def setup(db_session: Session) -> tuple[SpentChild, ToolGroup, int]:
    client = SpentChild([answer("SpawnSubagent", {"task": "look"}, "p1"), done("c1"), done("p2")])
    client.settled = []
    tools = ToolGroup([make_spawn_subagent_tool(llm_client=client), make_complete_tool()])
    run = engine.create_run(db_session, engine.RunSpec(system_prompt="s", initial_user_message="go", priority="high"))
    return client, tools, run.id


def child_of(s: Session, run_id: int) -> AgentRun:
    return s.scalars(select(AgentRun).where(AgentRun.parent_run_id == run_id)).one()


def test_the_child_goes_back_to_the_queue_and_the_parent_takes_its_result_later(db_session: Session) -> None:
    client, tools, run_id = setup(db_session)

    worker.tick(db_session, llm_client=client, tools_for_run=lambda _: tools)

    parent, child = db_session.get_one(AgentRun, run_id), child_of(db_session, run_id)
    assert (parent.status, child.status) == ("waiting_tool", "queued")
    assert child.not_before is not None

    worker.tick(db_session, llm_client=client, tools_for_run=lambda _: tools)
    assert client.calls == 2  # not due: neither is driven

    child.not_before = datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=1)
    db_session.commit()
    worker.tick(db_session, llm_client=client, tools_for_run=lambda _: tools)

    db_session.refresh(parent)
    assert (parent.status, child_of(db_session, run_id).status) == ("done", "done")
    # The resumed call's result is handed over when it arrives, not only with a later turn.
    assert (run_id, False, 1) in client.settled
    calls = [e for e in engine.list_events(db_session, run_id) if e.kind == "tool_call"]
    assert [e.payload["name"] for e in calls] == ["SpawnSubagent", "Complete"]


def test_ending_the_waiting_parent_ends_its_child(db_session: Session) -> None:
    client, tools, run_id = setup(db_session)
    worker.tick(db_session, llm_client=client, tools_for_run=lambda _: tools)

    engine.fail_run(db_session, run_id, "cancelled")

    assert child_of(db_session, run_id).status == "failed"


def test_a_child_whose_call_can_no_longer_run_is_ended(db_session: Session) -> None:
    client, tools, run_id = setup(db_session)
    worker.tick(db_session, llm_client=client, tools_for_run=lambda _: tools)
    child = child_of(db_session, run_id)
    child.not_before = datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=1)
    db_session.commit()

    worker.tick(db_session, llm_client=client, tools_for_run=lambda _: ToolGroup([make_complete_tool()]))

    assert child_of(db_session, run_id).status == "failed"
