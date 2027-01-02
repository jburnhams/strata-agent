"""Shared budget ledger: one set of totals for a run and its children, checked at every admission point.

Runs on the real engine against the migrated SQLite session; the model is a scripted fake (the only external edge),
and the tools are real `ToolSpec`s whose handlers change rows the way a sub-agent's spend would."""

from __future__ import annotations

import datetime
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import builtins, engine, llm
from strataagent.models import AgentRun, RunEvent
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, make_complete_tool


class _FakeLlm(llm.LlmClient):
    def __init__(self, responses: list[llm.LlmResponse]) -> None:
        self._responses = list(responses)

    def complete(self, request: llm.LlmRequest) -> llm.LlmResponse:
        return self._responses.pop(0)


def _events(s: Session, run_id: int) -> list[RunEvent]:
    return list(s.scalars(select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.seq)).all())


def test_tree_totals_and_the_shared_budget_refuse_a_child_whose_own_budget_is_fine(db_session: Session):
    root_spec = engine.RunSpec(initial_user_message="root", budgets=engine.RunBudgets(max_cost_usd=1.0))
    root = engine.create_run(db_session, root_spec)
    child = engine.create_run(db_session, engine.RunSpec(initial_user_message="c"), parent_run_id=root.id)
    root.cost_usd = 0.4
    child.cost_usd = 0.5
    db_session.commit()

    # 0.9 across the tree is under the root's 1.0, so the child may still be admitted.
    assert engine.ledger_reason(db_session, child, engine.RunSpec(initial_user_message="c")) is None

    grandchild = engine.create_run(db_session, engine.RunSpec(initial_user_message="g"), parent_run_id=child.id)
    grandchild.cost_usd = 0.2
    db_session.commit()

    # 1.1 across the tree is over the root's 1.0. The child's own 0.5 is far under its own 5.0 default, so the refusal
    # comes from the shared ledger, not from the child's own budget.
    reason = engine.ledger_reason(db_session, child, engine.RunSpec(initial_user_message="c"))
    assert reason == "max_cost_usd (1.0) reached"
    assert engine.ledger_reason(db_session, root, root_spec) == "max_cost_usd (1.0) reached"


def test_a_tool_scheduled_after_the_tree_runs_out_does_not_run(db_session: Session):
    # The first tool spends from a sibling run, which takes the shared budget over. The second call is scheduled in the
    # same turn, so it is refused at tool start. The ending call that finishes the run is still admitted.
    root = engine.create_run(
        db_session, engine.RunSpec(initial_user_message="go", budgets=engine.RunBudgets(max_cost_usd=0.01))
    )
    sibling = engine.create_run(db_session, engine.RunSpec(initial_user_message="s"), parent_run_id=root.id)
    second_calls: list[int] = []

    def spend_elsewhere(ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        row = ctx.session.get(AgentRun, sibling.id)
        assert row is not None
        row.cost_usd = 1.0
        ctx.session.commit()
        return ToolResult(text="spent")

    def second(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        second_calls.append(1)
        return ToolResult(text="ran")

    tools = ToolGroup(
        [
            ToolSpec(
                name="spend",
                description="Spend elsewhere",
                parameters={"type": "object", "properties": {}},
                handler=spend_elsewhere,
            ),
            ToolSpec(
                name="second",
                description="Second call in the same turn",
                parameters={"type": "object", "properties": {}},
                handler=second,
            ),
            make_complete_tool(),
        ]
    )
    fake = _FakeLlm(
        [
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(id="a", name="spend", arguments={}),
                    llm.LlmToolCall(id="b", name="second", arguments={}),
                ],
                usage=llm.LlmUsage(tokens_in=10, tokens_out=1, cost_usd=0.0),
            ),
            llm.LlmResponse(
                tool_calls=[llm.LlmToolCall(id="c", name="Complete", arguments={"status": "done", "summary": "stop"})],
                usage=llm.LlmUsage(tokens_in=10, tokens_out=1, cost_usd=0.0),
            ),
        ]
    )

    finished = engine.drive_run(db_session, root.id, llm_client=fake, tools=tools)

    assert second_calls == []
    stops = [e for e in _events(db_session, root.id) if e.kind == "budget_stop"]
    assert stops, "the refused call must be recorded as a budget_stop event"
    payload = json.loads(stops[0].payload_json)
    assert payload["admission_point"] == "tool_start"
    assert payload["budget"] == "max_cost_usd (0.01) reached"
    assert finished.status == "done"  # the ending call was admitted and finished the run


def test_a_sub_agent_is_not_spawned_once_the_tree_is_spent(db_session: Session):
    parent = engine.create_run(
        db_session,
        engine.RunSpec(initial_user_message="start", priority="normal", budgets=engine.RunBudgets(max_cost_usd=0.5)),
    )
    other = engine.create_run(db_session, engine.RunSpec(initial_user_message="other"), parent_run_id=parent.id)
    other.cost_usd = 0.6
    db_session.commit()

    spawn_tool = builtins.make_spawn_subagent_tool(llm_client=_FakeLlm([]), max_depth=2, default_max_turns=6)
    group = ToolGroup([spawn_tool])
    ctx = ToolContext(session=db_session, run_id=parent.id)
    children_before = db_session.scalars(select(AgentRun.id).where(AgentRun.parent_run_id == parent.id)).all()

    result = group.execute(ctx, "SpawnSubagent", {"task": "work", "mode": "isolated"})

    assert result.is_error
    assert result.text.startswith("aborted: budget_exhausted (max_cost_usd (0.5) reached)")
    # A direct call writes the same budget_stop event the engine loop writes, naming the spawn point.
    stops = [e for e in _events(db_session, parent.id) if e.kind == "budget_stop"]
    assert [json.loads(e.payload_json)["admission_point"] for e in stops] == ["sub_agent_spawn"]
    children_after = db_session.scalars(select(AgentRun.id).where(AgentRun.parent_run_id == parent.id)).all()
    assert sorted(children_after) == sorted(children_before)  # no child run was created


def test_a_tool_in_an_admitted_turn_runs_even_when_the_turn_cap_is_reached(db_session: Session):
    # The model's turn is admitted at max_turns=1, and that turn counts the run to its cap. Its tool call was scheduled
    # inside that admitted turn, so tool start checks tokens and spend, not turns, and the call still runs. The next
    # model request is the one refused.
    root = engine.create_run(
        db_session, engine.RunSpec(initial_user_message="go", budgets=engine.RunBudgets(max_turns=1))
    )
    ran: list[int] = []

    def work(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        ran.append(1)
        return ToolResult(text="worked")

    tools = ToolGroup(
        [
            ToolSpec(name="work", description="Work", parameters={"type": "object", "properties": {}}, handler=work),
            make_complete_tool(),
        ]
    )
    fake = _FakeLlm(
        [
            llm.LlmResponse(
                tool_calls=[llm.LlmToolCall(id="a", name="work", arguments={})],
                usage=llm.LlmUsage(tokens_in=10, tokens_out=1, cost_usd=0.0),
            ),
            llm.LlmResponse(
                tool_calls=[llm.LlmToolCall(id="c", name="Complete", arguments={"status": "done", "summary": "stop"})],
                usage=llm.LlmUsage(tokens_in=10, tokens_out=1, cost_usd=0.0),
            ),
        ]
    )

    engine.drive_run(db_session, root.id, llm_client=fake, tools=tools)

    assert ran == [1]
    stops = [e for e in _events(db_session, root.id) if e.kind == "budget_stop"]
    assert all(json.loads(e.payload_json)["admission_point"] == "model_request" for e in stops)


def test_a_refused_spawn_names_the_sub_agent_spawn_admission_point(db_session: Session):
    # The shared budget is spent by a sibling during the turn, then the spawn is scheduled in the same turn. The
    # refusal is recorded as a budget_stop naming sub_agent_spawn, not tool_start, and no child is created.
    root = engine.create_run(
        db_session,
        engine.RunSpec(initial_user_message="go", budgets=engine.RunBudgets(max_cost_usd=0.5)),
    )
    sibling = engine.create_run(db_session, engine.RunSpec(initial_user_message="s"), parent_run_id=root.id)

    def spend_elsewhere(ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        row = ctx.session.get(AgentRun, sibling.id)
        assert row is not None
        row.cost_usd = 1.0
        ctx.session.commit()
        return ToolResult(text="spent")

    tools = ToolGroup(
        [
            ToolSpec(
                name="spend",
                description="Spend",
                parameters={"type": "object", "properties": {}},
                handler=spend_elsewhere,
            ),
            builtins.make_spawn_subagent_tool(llm_client=_FakeLlm([]), max_depth=2, default_max_turns=6),
            make_complete_tool(),
        ]
    )
    fake = _FakeLlm(
        [
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(id="a", name="spend", arguments={}),
                    llm.LlmToolCall(id="b", name="SpawnSubagent", arguments={"task": "work", "mode": "isolated"}),
                ],
                usage=llm.LlmUsage(tokens_in=10, tokens_out=1, cost_usd=0.0),
            ),
            llm.LlmResponse(
                tool_calls=[llm.LlmToolCall(id="c", name="Complete", arguments={"status": "done", "summary": "stop"})],
                usage=llm.LlmUsage(tokens_in=10, tokens_out=1, cost_usd=0.0),
            ),
        ]
    )

    engine.drive_run(db_session, root.id, llm_client=fake, tools=tools)

    points = [
        json.loads(e.payload_json)["admission_point"] for e in _events(db_session, root.id) if e.kind == "budget_stop"
    ]
    assert "sub_agent_spawn" in points
    children = db_session.scalars(select(AgentRun.id).where(AgentRun.parent_run_id == root.id)).all()
    assert sorted(children) == sorted([sibling.id])  # no child run was created for the refused spawn


def test_a_run_over_its_time_gets_a_final_turn_to_write_up(db_session: Session):
    spec = engine.RunSpec(initial_user_message="go", budgets=engine.RunBudgets(max_seconds=60))
    run = engine.create_run(db_session, spec)
    assert engine.ledger_reason(db_session, run, spec) is None

    run.state_json = json.dumps(
        {
            **json.loads(run.state_json),
            engine.DRIVEN_AT: (datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=61)).isoformat(),
        }
    )
    db_session.commit()
    # Only a model request is refused: a tool scheduled inside an admitted turn still runs.
    assert engine.ledger_reason(db_session, run, spec, count_turns=False) is None

    fake = _FakeLlm(
        [
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="end", name="Complete", arguments={"status": "blocked", "summary": "no access to the repo"}
                    )
                ]
            )
        ]
    )
    finished = engine.drive_run(
        db_session, run.id, llm_client=fake, tools=ToolGroup([make_complete_tool()]), artifact_root=None
    )

    assert finished.status == "blocked"  # more time would not help, so the final turn's answer stands
    assert [e.kind for e in _events(db_session, run.id)].count("budget_stop") == 1


def test_a_reader_is_paid_from_room_of_its_own_in_the_root_ledger_and_its_turns_are_not_the_roots(db_session: Session):
    budgets = engine.RunBudgets(max_turns=2, max_cost_usd=1.0, reader_cost_usd=2.0)
    root_spec = engine.RunSpec(initial_user_message="author", budgets=budgets)
    root = engine.create_run(db_session, root_spec)
    spec = engine.RunSpec(initial_user_message="r", context={engine.READER_OF: "digest"})
    reader = engine.create_run(db_session, spec, parent_run_id=root.id)
    root.turns, root.cost_usd = 1, 0.5
    reader.turns, reader.cost_usd = 10, 2.0
    db_session.commit()

    # 2.5 in the tree and 11 turns: within 1 + 2, and the reader's turns are not the author's.
    assert engine.ledger_reason(db_session, root, root_spec) is None
    root.turns = 2
    db_session.commit()
    assert engine.ledger_reason(db_session, reader, spec) is None  # asked for on the author's last turn, it still runs
    assert engine.ledger_reason(db_session, root, root_spec) == "max_turns (2) reached"

    # The author's own spend is held to what it was before readers were charged to it.
    root.turns, root.cost_usd = 1, 1.0
    db_session.commit()
    assert engine.ledger_reason(db_session, root, root_spec) == "max_cost_usd (1.0) reached"
    root.cost_usd = 0.5
    reader.cost_usd = 2.5
    db_session.commit()
    assert (
        engine.ledger_reason(db_session, root, root_spec) == "tree max_cost_usd (3.0 = 1.0 + 2.0 for readers) reached"
    )
