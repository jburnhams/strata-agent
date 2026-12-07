"""One driver per run step: a driver that loses the claim must not submit a model turn or drive the run further.

Two sessions on the same migrated SQLite database stand in for two workers. The first session holds the run as it was
read; the second session takes the step and commits. The model is a counting fake, the only external edge."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from strataagent import engine, llm
from strataagent.models import AgentRun
from strataagent.tools import ToolGroup


class _CountingLlm(llm.LlmClient):
    def __init__(self) -> None:
        self.submitted = 0

    def complete(self, request: llm.LlmRequest) -> llm.LlmResponse:
        raise AssertionError("a losing driver must not call the model")

    def submit_async(self, req: llm.LlmRequest) -> int:
        self.submitted += 1
        return 1

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        raise AssertionError("a losing driver must not poll")


def test_a_queued_run_another_driver_has_taken_is_not_submitted(db_session: Session):
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="hello", priority="normal"))
    db_session.commit()
    assert run.status == "queued"  # this driver read the run while it was still queued

    other = Session(db_session.get_bind())
    try:
        taken = other.get_one(AgentRun, run.id)
        taken.status = "waiting_llm"
        taken.pending_llm_job_id = 7
        other.commit()
    finally:
        other.close()

    client = _CountingLlm()
    assert engine.drive_or_yield(db_session, run.id, llm_client=client, tools=ToolGroup([])) is None
    assert client.submitted == 0


def test_a_queued_run_is_claimed_and_submitted_once_by_the_winner(db_session: Session):
    # Batch-priority runs submit and park, so the winner's step ends at `waiting_llm` after one submission.
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="hello", priority="normal"))
    db_session.commit()

    client = _CountingLlm()
    driven = engine.drive_or_yield(db_session, run.id, llm_client=client, tools=ToolGroup([]))
    assert driven is not None
    assert driven.status == "waiting_llm"
    assert client.submitted == 1


def test_a_local_storage_failure_keeps_a_finished_task_parked_for_another_fetch(db_session: Session):
    # The task finished on the server, but storing its result failed locally. The handle must stay parked so a later
    # poll fetches the result again, instead of reporting the outcome as unknown and dropping the continuation.
    from strataagent import tools as tools_mod

    def store_fails(ctx: tools_mod.ToolContext, _args: dict[str, Any]) -> tools_mod.ToolResult:
        raise OSError("disk full")

    handle = tools_mod.PendingMcpTask(
        server="srv", tool="publish", task_id="t1", arguments_digest="d", ttl_ms=None, deadline=1e12, poll_at=0.0
    )
    group = tools_mod.ToolGroup(
        [tools_mod.ToolSpec(name="publish", description="", parameters={}, handler=store_fails, follows_mcp_tasks=True)]
    )
    ctx = tools_mod.ToolContext(session=db_session, run_id=1, pending_mcp=handle)
    res = group.execute(ctx, "publish", {})
    assert res.outcome is None
    assert res.pending_mcp is not None
    assert res.pending_mcp.task_id == "t1"
    assert res.pending_mcp.poll_at > handle.poll_at
