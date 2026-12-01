import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent import engine, llm, pipelines
from strataagent.tools import ToolGroup, make_complete_tool
from tests.unit.test_engine import FakeLlm


def test_hybrid_deterministic_and_batched_agent_pipeline(db_session: Session, tmp_path: Path):
    def propose(_s: Session, data: dict[str, Any], _root: Path | None) -> dict[str, Any]:
        return {"candidates": ["arc", "cubic"], "source": data["image"]}

    def export_stage(_s: Session, data: dict[str, Any], _root: Path | None) -> dict[str, Any]:
        return {"svg": f"<svg>{data['choose']['summary']}</svg>"}

    pipe = pipelines.Pipeline(
        name="vectorise-pilot",
        stages=[
            pipelines.DeterministicStage(name="propose", fn=propose),
            pipelines.AgentStage(
                name="choose",
                build_spec=lambda d: engine.RunSpec(
                    model="claude-haiku",
                    priority="normal",
                    initial_user_message=f"Pick best of {d['candidates']} for {d['source']}",
                ),
                build_tools=lambda _d: ToolGroup([make_complete_tool()]),
            ),
            pipelines.DeterministicStage(name="export", fn=export_stage),
        ],
    )

    fake = FakeLlm()
    pr = pipelines.start_pipeline(db_session, pipe, {"image": "plate1.png"}, llm_client=fake, artifact_root=tmp_path)
    assert pr.status == "waiting"
    assert pr.current_stage == 1

    # Complete the parked batch job and resume the pipeline.
    fake.finish_job(
        100,
        llm.LlmResponse(
            tool_calls=[llm.LlmToolCall(id="c1", name="Complete", arguments={"status": "done", "summary": "cubic"})]
        ),
    )
    done = pipelines.advance_pipeline(db_session, pr.id, pipe, llm_client=fake, artifact_root=tmp_path)
    assert done.status == "done"
    out = json.loads(done.output_json or "{}")
    assert out["svg"] == "<svg>cubic</svg>"
    # Advancing a completed pipeline is a no-op.
    assert pipelines.advance_pipeline(db_session, pr.id, pipe, llm_client=fake).status == "done"


def test_pipeline_failure_paths(db_session: Session):
    def explode(_s: Session, _d: dict[str, Any], _r: Path | None) -> dict[str, Any]:
        raise RuntimeError("bad geometry")

    p1 = pipelines.Pipeline(name="fail-det", stages=[pipelines.DeterministicStage(name="boom", fn=explode)])
    pr1 = pipelines.start_pipeline(db_session, p1, {}, llm_client=FakeLlm())
    assert pr1.status == "failed"
    assert "bad geometry" in (pr1.output_json or "")

    p2 = pipelines.Pipeline(
        name="fail-agent",
        stages=[
            pipelines.AgentStage(
                name="decide",
                build_spec=lambda _d: engine.RunSpec(model="m", priority="high", initial_user_message="go"),
                build_tools=lambda _d: ToolGroup([make_complete_tool()]),
            )
        ],
    )
    pr2 = pipelines.start_pipeline(
        db_session,
        p2,
        {},
        llm_client=FakeLlm(
            [
                llm.LlmResponse(
                    tool_calls=[
                        llm.LlmToolCall(id="c1", name="Complete", arguments={"status": "blocked", "summary": "unclear"})
                    ]
                )
            ]
        ),
    )
    assert pr2.status == "blocked"

    with pytest.raises(KeyError, match="no pipeline run 999"):
        pipelines.advance_pipeline(db_session, 999, p2, llm_client=FakeLlm())


def test_pipeline_budget_exhausted_is_terminal_on_resume(db_session: Session):
    from sqlalchemy import select

    from strataagent import builtins
    from strataagent.models import AgentRun

    p = pipelines.Pipeline(
        name="budget-agent",
        stages=[
            pipelines.AgentStage(
                name="work",
                build_spec=lambda _d: engine.RunSpec(
                    model="m",
                    priority="high",
                    initial_user_message="go",
                    budgets=engine.RunBudgets(max_turns=1),
                ),
                build_tools=lambda _d: ToolGroup([builtins.make_read_tool(), make_complete_tool()]),
            )
        ],
    )
    fake = FakeLlm(
        [
            llm.LlmResponse(
                tool_calls=[llm.LlmToolCall(id="c1", name="Read", arguments={"ref": f"artifact://{'0' * 64}"})]
            ),
            llm.LlmResponse(
                tool_calls=[llm.LlmToolCall(id="c2", name="Read", arguments={"ref": f"artifact://{'0' * 64}"})]
            ),
        ]
    )
    pr = pipelines.start_pipeline(db_session, p, {}, llm_client=fake)
    assert pr.status == "budget_exhausted"
    runs_before = len(db_session.scalars(select(AgentRun)).all())
    assert runs_before == 1

    # Resuming a budget-exhausted pipeline must be a no-op (no second AgentRun created).
    resumed = pipelines.advance_pipeline(db_session, pr.id, p, llm_client=FakeLlm([]))
    assert resumed.status == "budget_exhausted"
    assert len(db_session.scalars(select(AgentRun)).all()) == 1
