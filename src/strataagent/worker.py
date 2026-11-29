"""Execution and batch-polling worker connecting queued/parked Keel Core runs to `strata-models`.

`tick()` performs one pass: resumes any `waiting_llm` runs whose `strata-models` batch jobs finished, then drives any
`queued` runs (high-priority runs complete synchronously; normal/low runs submit to `strata-models` and park)."""

from collections.abc import Callable
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import engine, llm, settings
from strataagent.models import AgentRun
from strataagent.tools import ToolGroup, make_complete_tool


def default_tools_for_run(run: AgentRun) -> ToolGroup:
    """Default tool group for a generic run: adds `Complete` when frozen criteria were configured."""
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    if spec.criteria:
        return ToolGroup([make_complete_tool(criteria=spec.criteria)])
    return ToolGroup([])


def default_client() -> llm.StrataModelsClient:
    """Build a `StrataModelsClient` from the configured `models_url` setting."""
    return llm.StrataModelsClient(settings.models_url())


def step_one(
    s: Session,
    run_id: int,
    *,
    llm_client: llm.LlmClient | None = None,
    tools_for_run: Callable[[AgentRun], ToolGroup] = default_tools_for_run,
    artifact_root: Path | None = None,
) -> engine.RunSummary:
    """Advance or drive one run against `strata-models` and return its updated summary."""
    row = s.get(AgentRun, run_id)
    if row is None:
        raise KeyError(f"There is no run {run_id}.")
    client = llm_client or default_client()
    tools = tools_for_run(row)
    updated = engine.drive_run(s, run_id, llm_client=client, tools=tools, artifact_root=artifact_root)
    return engine.summarize_run(updated)


def tick(
    s: Session,
    *,
    llm_client: llm.LlmClient | None = None,
    tools_for_run: Callable[[AgentRun], ToolGroup] = default_tools_for_run,
    artifact_root: Path | None = None,
) -> list[engine.RunSummary]:
    """One worker pass: resume finished `waiting_llm` batch jobs, then drive all `queued` runs."""
    client = llm_client or default_client()
    touched: list[engine.RunSummary] = []

    resumed = engine.resume_waiting_runs(s, llm_client=client, tools_for_run=tools_for_run, artifact_root=artifact_root)
    touched.extend(engine.summarize_run(r) for r in resumed)

    queued = list(s.scalars(select(AgentRun).where(AgentRun.status == "queued").order_by(AgentRun.id)).all())
    for row in queued:
        updated = engine.drive_run(s, row.id, llm_client=client, tools=tools_for_run(row), artifact_root=artifact_root)
        touched.append(engine.summarize_run(updated))
    return touched
