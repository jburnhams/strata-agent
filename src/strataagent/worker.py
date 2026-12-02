"""Execution and batch-polling worker connecting queued/parked Keel Core runs to `strata-models`.

`tick()` performs one pass: resumes any `waiting_llm` runs whose `strata-models` batch jobs finished, then drives any
`queued` runs (high-priority runs complete synchronously; normal/low runs submit to `strata-models` and park)."""

from collections.abc import Callable
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import engine, llm, mcp_client, settings
from strataagent.builtins import keel_builtin_tools
from strataagent.models import AgentRun
from strataagent.tools import ToolGroup, ToolSpec, make_complete_tool
from strataagent.vectorise import agent_harness


def _mcp_tools_for_spec(spec: engine.RunSpec) -> list[ToolSpec]:
    remote: list[ToolSpec] = []
    for url in spec.mcp_servers:
        remote.extend(mcp_client.load_mcp_tools(url))
    return remote


def default_tools_for_run(
    run: AgentRun, artifact_root: Path | None = None, *, llm_client: llm.LlmClient | None = None
) -> ToolGroup:
    """Tool group for a run: rebuilt from its workload context (vectorisation) + optional MCP servers, else Keel built-ins."""
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    extra = _mcp_tools_for_spec(spec)
    if spec.context.get("workload") == agent_harness.WORKLOAD:
        base = agent_harness.tools_for_vectorise_run(run, root=artifact_root, llm_client=llm_client)
        for remote_spec in extra:
            base.add(remote_spec)
        return base
    if spec.criteria or extra:
        return ToolGroup([*extra, *keel_builtin_tools(), make_complete_tool(criteria=spec.criteria)])
    return ToolGroup([])


def default_client() -> llm.StrataModelsClient:
    """Build a `StrataModelsClient` from the configured `models_url` setting."""
    return llm.StrataModelsClient(settings.models_url())


def _finish(s: Session, run: AgentRun, artifact_root: Path | None) -> engine.RunSummary:
    """Summarise `run`, first recording a finished workload run's result (a vectorisation candidate) when it has one."""
    if run.status in engine.TERMINAL_STATUSES:
        agent_harness.finalize_run(s, run, root=artifact_root)
    return engine.summarize_run(run)


def _resolve_tools_for_run(
    tools_for_run: Callable[[AgentRun], ToolGroup] | None,
    artifact_root: Path | None,
    llm_client: llm.LlmClient | None = None,
) -> Callable[[AgentRun], ToolGroup]:
    if tools_for_run is not None:
        return tools_for_run

    def _default(run: AgentRun) -> ToolGroup:
        return default_tools_for_run(run, artifact_root, llm_client=llm_client)

    return _default


def step_one(
    s: Session,
    run_id: int,
    *,
    llm_client: llm.LlmClient | None = None,
    tools_for_run: Callable[[AgentRun], ToolGroup] | None = None,
    artifact_root: Path | None = None,
) -> engine.RunSummary:
    """Advance or drive one run against `strata-models` and return its updated summary."""
    row = s.get(AgentRun, run_id)
    if row is None:
        raise KeyError(f"There is no run {run_id}.")
    client = llm_client or default_client()
    tools = _resolve_tools_for_run(tools_for_run, artifact_root, client)(row)
    updated = engine.drive_run(s, run_id, llm_client=client, tools=tools, artifact_root=artifact_root)
    return _finish(s, updated, artifact_root)


def tick(
    s: Session,
    *,
    llm_client: llm.LlmClient | None = None,
    tools_for_run: Callable[[AgentRun], ToolGroup] | None = None,
    artifact_root: Path | None = None,
) -> list[engine.RunSummary]:
    """One worker pass: resume finished `waiting_llm` batch jobs, then drive all `queued` runs."""
    client = llm_client or default_client()
    touched: list[engine.RunSummary] = []
    resolver = _resolve_tools_for_run(tools_for_run, artifact_root, client)

    resumed = engine.resume_waiting_runs(s, llm_client=client, tools_for_run=resolver, artifact_root=artifact_root)
    touched.extend(_finish(s, r, artifact_root) for r in resumed)

    queued = list(s.scalars(select(AgentRun).where(AgentRun.status == "queued").order_by(AgentRun.id)).all())
    for row in queued:
        updated = engine.drive_run(s, row.id, llm_client=client, tools=resolver(row), artifact_root=artifact_root)
        touched.append(_finish(s, updated, artifact_root))
    return touched
