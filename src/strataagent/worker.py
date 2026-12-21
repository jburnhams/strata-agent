"""Execution and batch-polling worker connecting queued/parked Keel Core runs to `strata-models`.

`tick()` performs one pass: advances parked model jobs and MCP tasks, then drives any
`queued` runs (high-priority runs complete synchronously; normal/low runs submit to `strata-models` and park)."""

import datetime
import json
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from strataagent import channels, clarify, engine, gates, llm, mcp_client, settings, spinoffs
from strataagent.authoring import runner as authoring_runner
from strataagent.builtins import keel_builtin_tools, make_ask_user_tool
from strataagent.continuations import statuses_for
from strataagent.diagrams import harness as diagram_harness
from strataagent.lessons import harness as lesson_harness
from strataagent.models import AgentRun, PipelineRun
from strataagent.stories import harness as story_harness
from strataagent.tools import ToolGroup, ToolOverride, make_complete_tool
from strataagent.vectorise import agent_harness

logger = logging.getLogger(__name__)


def _attach_mcp_tools(group: ToolGroup, spec: engine.RunSpec, run: AgentRun) -> None:
    """Attach tools from `spec.mcp_servers`, auto-deferring large catalogs and namespacing colliding names.

    Tool snapshots: the first attach of a server pins its catalog digest in the run's state. Every later attach (a
    resumed batch, a worker restart) must see the same digest, or the run is refused rather than continued on tools
    the run never agreed to. Pins live in `run.state_json`, so `drive_run` persists them with the rest of the state."""
    if not spec.mcp_servers:
        return
    state: dict[str, Any] = json.loads(run.state_json)
    pins: dict[str, str] = dict(state.get(engine.MCP_SNAPSHOTS_KEY) or {})
    existing = {s["function"]["name"] for s in group.advertised_schemas()}
    for idx, url in enumerate(spec.mcp_servers, start=1):
        deferred_prefix = ""
        if "SearchMcpTools" in existing or "CallMcpTool" in existing:
            deferred_prefix = f"mcp{idx}_"
            suffix = 2
            while f"{deferred_prefix}SearchMcpTools" in existing or f"{deferred_prefix}CallMcpTool" in existing:
                deferred_prefix = f"mcp{idx}_{suffix}_"
                suffix += 1
        if spec.mcp_tools == "eager":
            # Same binding the stage built: every tool as its own schema, whatever the catalog size.
            remote_specs, digest = mcp_client.discover_mcp_tools(url)
        else:
            remote_specs, digest = mcp_client.discover_mcp_tools_auto(
                url, defer_threshold=spec.mcp_defer_threshold, deferred_prefix=deferred_prefix
            )
        group.task_pollers[mcp_client.server_key(url)] = mcp_client.task_poller(url)
        key = mcp_client.server_key(url)
        pinned = pins.get(key)
        if pinned is None:
            pins[key] = digest
        elif pinned != digest:
            raise mcp_client.McpToolSnapshotChanged(key, pinned, digest)
        # Allocate public names in name order, not catalog order: the digest ignores order, so a reordered catalog is
        # accepted, and a collision (`Read` vs a built-in `Read`) must not then hand an existing name to another tool.
        for remote_spec in sorted(remote_specs, key=lambda t: t.name):
            public = remote_spec.name
            if public in existing:
                public = f"mcp{idx}_{remote_spec.name}"
                suffix = 2
                while public in existing:
                    public = f"mcp{idx}_{remote_spec.name}_{suffix}"
                    suffix += 1
                group.add(remote_spec, ToolOverride(rename=public))
            else:
                group.add(remote_spec)
            existing.add(public)
    # Written only once every server attached cleanly: a refusal part-way through must not leave a pin behind for a
    # server whose run never continued.
    if pins != dict(state.get(engine.MCP_SNAPSHOTS_KEY) or {}):
        state[engine.MCP_SNAPSHOTS_KEY] = pins
        run.state_json = json.dumps(state)


def default_tools_for_run(
    run: AgentRun, artifact_root: Path | None = None, *, llm_client: llm.LlmClient | None = None
) -> ToolGroup:
    """Tool group for a run: rebuilt from its workload context (vectorisation) + optional MCP servers, else Keel built-ins."""
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    if spec.context.get("workload") == diagram_harness.WORKLOAD:
        group = diagram_harness.tools_for_run(run, root=artifact_root, llm_client=llm_client)
        _attach_mcp_tools(group, spec, run)
        return group
    if spec.context.get("workload") == authoring_runner.WORKLOAD:
        group = authoring_runner.tools_for_run(run, root=artifact_root, llm_client=llm_client)
        _attach_mcp_tools(group, spec, run)
        return group
    if spec.context.get("workload") == story_harness.WORKLOAD:
        group = story_harness.tools_for_run(run, root=artifact_root, llm_client=llm_client)
        _attach_mcp_tools(group, spec, run)
        return group
    if spec.context.get("workload") == lesson_harness.WORKLOAD:
        group = lesson_harness.tools_for_run(run, root=artifact_root, llm_client=llm_client)
        _attach_mcp_tools(group, spec, run)
        return group
    if spec.context.get("workload") == agent_harness.WORKLOAD:
        group = agent_harness.tools_for_vectorise_run(run, root=artifact_root, llm_client=llm_client)
        _attach_mcp_tools(group, spec, run)
        return group
    if spec.criteria or spec.mcp_servers or spec.ask_user or spec.keel_tools or spec.spinoffs is not None:
        starts_on: dict[str, list[str]] = {
            e.on.spinoff: statuses_for(e) for e in spec.continuations if e.on.spinoff is not None
        }
        group = ToolGroup(
            [
                *keel_builtin_tools(),
                make_complete_tool(criteria=spec.criteria, spinoffs=spec.spinoffs, starts_on=starts_on),
            ]
        )
        if spec.ask_user:
            group.add(make_ask_user_tool())
        _attach_mcp_tools(group, spec, run)
        return group
    return ToolGroup([])


def _mcp_failure(e: mcp_client.McpError) -> str:
    """The reason a run is failed with when its MCP tools cannot be attached.

    A snapshot refusal already names itself (see `McpToolSnapshotChanged`), so it is not prefixed as a discovery
    failure; `engine.repin_run` finds refusals by that prefix."""
    if isinstance(e, mcp_client.McpToolSnapshotChanged):
        return str(e)
    return f"MCP tool discovery failed: {e}"


def default_client() -> llm.StrataModelsClient:
    """Build a `StrataModelsClient` from the configured `models_url` setting."""
    return llm.StrataModelsClient(settings.models_url())


def _superseded(s: Session, run: AgentRun) -> bool:
    """Whether a retry has replaced `run` as its pipeline stage's attempt. A superseded run must not be finalised: its
    output would be recorded as the item's candidate, and its failure would block the replacement."""
    if run.pipeline_run_id is None:
        return False
    pr = s.get(PipelineRun, run.pipeline_run_id)
    attempts = json.loads(pr.state_json).get("attempts") if pr is not None else None
    return bool(attempts) and run.id in attempts and attempts[-1] != run.id


def _is_stage_handover(s: Session, run: AgentRun) -> bool:
    """A queued run that an approval made its pipeline stage's attempt. Only `advance_pipeline` has the stage's own
    tools (and completion gate) for it; the generic tools here would act without them and finish the stage early."""
    if run.status != "queued" or run.pipeline_run_id is None:
        return False
    pr = s.get(PipelineRun, run.pipeline_run_id)
    if pr is None or pr.pipeline_name == gates.PIPELINE or spinoffs.is_template(pr):
        return False  # the worker's generic tools are the stage's own tools for these
    state = json.loads(pr.state_json)
    return run.id in state.get("handovers", []) and state.get("active_run_id") == run.id


def _finish(
    s: Session, run: AgentRun, artifact_root: Path | None, llm_client: llm.LlmClient | None = None
) -> engine.RunSummary:
    """Summarise `run`, first recording a finished workload run's result (a vectorisation candidate) when it has one."""
    if run.status in engine.TERMINAL_STATUSES and not _superseded(s, run):
        agent_harness.finalize_run(s, run, root=artifact_root)
        authoring_runner.finalize_run(s, run, root=artifact_root)
        from strataagent.etch import service as etch_service

        etch_service.sync(s, run)
        if isinstance(llm_client, ZeroCostClient) and workload(run):
            try:
                diagram_harness.analyse_once(s, run, client=llm_client, root=artifact_root)
            except (RuntimeError, ValueError, llm.LlmError):
                logger.warning("The after-run analysis of run %s failed", run.id, exc_info=True)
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
    etch: bool = False,
) -> engine.RunSummary:
    """Advance or drive one run against `strata-models` and return its updated summary."""
    row = s.get(AgentRun, run_id)
    if row is None:
        raise KeyError(f"There is no run {run_id}.")
    if row.status in engine.TERMINAL_STATUSES:
        return _finish(s, row, artifact_root)
    if row.status == "waiting_human":
        # Parked on a question: nothing to drive, and rebuilding its tools (MCP discovery) could fail the run.
        return engine.summarize_run(row)
    pending = engine.pending_mcp_task(row)
    if pending and time.time() < min(pending.poll_at, pending.deadline):
        return engine.summarize_run(row)
    client = llm_client
    etch_client: ZeroCostClient | None = None
    try:
        from strataagent.etch import service as etch_service
        from strataagent.etch.budget import BudgetProofError, ZeroCostClient

        etch_owned = etch_service.workload(row)
        if etch_owned and not etch:
            raise BudgetProofError(
                "Etch execution requires an explicitly enabled worker pass; no model request was made.",
                code="execution_disabled",
            )
        etch_client = client if isinstance(client, ZeroCostClient) else etch_service.execution_client(s, row) if etch_owned else None
        if etch_owned:
            if client is not None and not isinstance(client, ZeroCostClient):
                raise BudgetProofError(
                    "An Etch run needs its exact zero-cost client; the ordinary worker client is not a substitute.",
                    code="execution_disabled",
                )
            etch_service.bind_execution(s, row, etch_client)
            client = etch_client
            client = etch_client
        else:
            client = client or default_client()
        tools = (
            tools_for_run(row)
            if tools_for_run is not None
            else default_tools_for_run(row, artifact_root, llm_client=client)
        )
    except BudgetProofError as e:
        # No completion has been admitted. A pending MCP task is deliberately not joined to the Etch service API.
        s.rollback()
        current = s.get_one(AgentRun, run_id)
        etch_service.refuse(s, current, e)
        return engine.summarize_run(current)
    except (llm.LlmError, ValueError, LookupError) as e:
        if isinstance(e, BudgetProofError):
            if row.status != "waiting_tool":
                s.rollback()
                etch_service.refuse(s, s.get_one(AgentRun, run_id), e)
                return engine.summarize_run(s.get_one(AgentRun, run_id))
            # An acknowledged tool call may already have acted; let the engine put that continuation in blocked state.
            outcome = "wait"
            return _finish(s, engine.fail_run(s, run_id, str(e)), artifact_root)
        outcome = engine.classify_setup_failure(pending, e)
        if outcome == "wait":
            return engine.summarize_run(row)
        message = _mcp_failure(e) if isinstance(e, mcp_client.McpError) else f"Tool setup failed: {e}"
        if outcome == "hold":
            return _finish(s, engine.hold_refused_run(s, run_id, message), artifact_root)
        cause: Literal["lease_lost"] | None = "lease_lost" if outcome == "lease_lost" else None
        return _finish(s, engine.fail_run(s, run_id, message, failure_kind=cause), artifact_root, client)
    updated = engine.drive_or_yield(s, run_id, llm_client=client, tools=tools, artifact_root=artifact_root)
    if updated is None:
        # Another worker holds this run's step; report it as it stands rather than driving it here.
        return engine.summarize_run(s.get_one(AgentRun, run_id))
    return _finish(s, updated, artifact_root, client)


def tick(
    s: Session,
    *,
    llm_client: llm.LlmClient | None = None,
    tools_for_run: Callable[[AgentRun], ToolGroup] | None = None,
    artifact_root: Path | None = None,
    cluster_reports: Callable[[Session, llm.LlmClient | None], object] | None = None,
    review_retrospect: Callable[[Session, llm.LlmClient | None], object] | None = None,
    etch: bool = False,
) -> list[engine.RunSummary]:
    """One worker pass: advance parked model jobs and MCP tasks, then drive queued runs. `cluster_reports` (the worker command passes
    `reportclusters.AutoRefresh`) then groups new problem reports and learnings."""
    client = llm_client or default_client()
    touched: list[engine.RunSummary] = []
    resolver = _resolve_tools_for_run(tools_for_run, artifact_root, client)

    gates.expire(s)
    clarify.expire(s)
    spinoffs.expire(s)
    try:
        channels.sync(s)
    except (
        Exception
    ):  # a channel problem (GitHub, a bad row) must not stop unrelated runs; the gate stays for the run page
        logger.exception("syncing gate channels failed; carrying on with the runs")
        s.rollback()
    # The engine commits terminal status before workload finalization. Recover the gap after a crash.
    unfinished = list(
        s.scalars(
            select(AgentRun)
            .join(PipelineRun, PipelineRun.id == AgentRun.pipeline_run_id)
            .where(
                PipelineRun.pipeline_name == gates.PIPELINE,
                PipelineRun.status == "running",
                AgentRun.status.in_(engine.TERMINAL_STATUSES),
            )
        )
    )
    touched.extend(_finish(s, row, artifact_root) for row in unfinished if not _superseded(s, row))

    # Ordinary runs use the same parked-run sweep. Etch runs instead take `step_one`, which restores
    # its guarded client for polling as well as replayed judging tools.
    ordinary_waiting = None
    if not etch:
        from strataagent.models import EtchRequest

        ordinary_waiting = set(
            s.scalars(select(AgentRun.id).outerjoin(EtchRequest, EtchRequest.run_id == AgentRun.id).where(EtchRequest.id.is_(None)))
        )
    resumed = engine.resume_waiting_runs(
        s, llm_client=client, tools_for_run=resolver, artifact_root=artifact_root, run_ids=ordinary_waiting
    )
    touched.extend(_finish(s, r, artifact_root, client) for r in resumed)
    if etch:
        from strataagent.models import EtchRequest

        eligible = list(
            s.scalars(
                select(AgentRun.id)
                .join(EtchRequest, EtchRequest.run_id == AgentRun.id)
                .where(EtchRequest.revoked_at.is_(None), AgentRun.status.in_(("waiting_llm", "waiting_tool")))
                .order_by(AgentRun.id)
            )
        )
        for run_id in eligible:
            touched.append(step_one(s, run_id, artifact_root=artifact_root, etch=True))
    now = datetime.datetime.now(datetime.UTC)
    queued = list(
        s.scalars(
            select(AgentRun)
            .where(
                or_(
                    AgentRun.status == "queued",
                    and_(AgentRun.status == "running", AgentRun.lease_token.is_not(None), AgentRun.lease_until < now),
                )
            )
            .order_by(AgentRun.id)
        ).all()
    )
    for row in queued:
        from strataagent.etch import service as etch_service

        if etch_service.workload(row) and not etch:
            continue  # Reserved for the explicitly enabled Etch worker, never the normal model client.
        if _is_stage_handover(s, row):
            continue
        try:
            touched.append(step_one(s, row.id, tools_for_run=resolver, artifact_root=artifact_root, etch=etch))
        except engine.RunClaimLost:
            continue
    # Last, so a run that ended in this pass has its proposals filed now; its parent resumes on a later pass.
    try:
        spinoffs.advance_all(s)
    except Exception:  # a bad spin-off row must not stop the worker; it is retried on the next pass
        logger.exception("advancing spin-off pipeline runs failed; carrying on")
        s.rollback()
    if cluster_reports is not None:
        cluster_reports(s, client)  # reports its own failures and backs off
    if review_retrospect is not None:
        review_retrospect(s, client)  # picks its own reviews, on a thread of its own, and backs off after a failure
    return touched
