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

from sqlalchemy import and_, case, or_, select
from sqlalchemy.orm import Session

from strataagent import channels, clarify, clients, engine, gates, llm, mcp_client, settings, spinoffs
from strataagent.authoring import runner as authoring_runner
from strataagent.builtins import keel_builtin_tools, make_ask_user_tool
from strataagent.continuations import statuses_for
from strataagent.diagrams import harness as diagram_harness
from strataagent.lessons import harness as lesson_harness
from strataagent.models import AgentRun, AuthoringRun, PipelineRun
from strataagent.review import queue as review_queue
from strataagent.slots import Slots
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


def default_client() -> llm.LlmClient:
    """Build the client the `llm_backend` setting names."""
    return clients.make_client(settings.models_url())


def _superseded(s: Session, run: AgentRun) -> bool:
    """Whether a retry has replaced `run` as its pipeline stage's attempt. A superseded run must not be finalised: its
    output would be recorded as the item's candidate, and its failure would block the replacement."""
    if run.pipeline_run_id is None:
        return False
    pr = s.get(PipelineRun, run.pipeline_run_id)
    attempts = json.loads(pr.state_json).get("attempts") if pr is not None else None
    return bool(attempts) and run.id in attempts and attempts[-1] != run.id


def _is_stage_handover(s: Session, run: AgentRun) -> bool:
    """A queued or stalled run that an approval made its pipeline stage's attempt. Only `advance_pipeline` has the stage's own
    tools (and completion gate) for it; the generic tools here would act without them and finish the stage early."""
    if run.status not in ("queued", "running") or run.pipeline_run_id is None:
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
        if llm_client is not None:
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


def _may_defer(run: AgentRun) -> bool:
    """Only a run that nothing is waiting on inline can go back to the queue on a spent plan: a pipeline stage or a sub-agent is
    driven by whatever made it, with its own tools, so it waits in place and keeps its lease instead."""
    return run.pipeline_run_id is None and run.parent_run_id is None


def _generic_tools_fit(s: Session, run: AgentRun) -> bool:
    """Whether the worker's generic tools are this run's own. A sub-agent's and most pipeline stages' tools exist only in
    whatever drives them, so a stalled one is left for that driver and listed as stranded."""
    if run.parent_run_id is not None:
        return False
    if run.pipeline_run_id is None:
        return True
    pr = s.get(PipelineRun, run.pipeline_run_id)
    return pr is None or pr.pipeline_name == gates.PIPELINE or spinoffs.is_template(pr)


def _safe_to_take(s: Session, run: AgentRun) -> bool:
    """Whether a stalled run holding no lease may be driven by the worker. One that has spawned a run may still be inside that
    tool call however old it looks, and with no lease there is nothing to fence the first driver with: it is only listed."""
    spawned = s.scalar(select(AgentRun.id).where(AgentRun.parent_run_id == run.id).limit(1))
    return spawned is None and _generic_tools_fit(s, run)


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
    if row.status in engine.TERMINAL_STATUSES:
        return _finish(s, row, artifact_root)
    if row.status == "waiting_human":
        # Parked on a question: nothing to drive, and rebuilding its tools (MCP discovery) could fail the run.
        return engine.summarize_run(row)
    if row.status == "queued" and row.not_before and engine.aware(row.not_before) > datetime.datetime.now(datetime.UTC):
        return engine.summarize_run(row)  # a slot or a step request must not undo the wait the queue scan honours
    pending = engine.pending_mcp_task(row)
    if pending and time.time() < min(pending.poll_at, pending.deadline):
        return engine.summarize_run(row)
    client = llm_client or default_client()
    try:
        tools = _resolve_tools_for_run(tools_for_run, artifact_root, client)(row)
    except Exception as e:
        outcome = engine.classify_setup_failure(pending, e)
        if outcome == "wait":
            return engine.summarize_run(row)
        message = _mcp_failure(e) if isinstance(e, mcp_client.McpError) else f"Tool setup failed: {e}"
        if outcome == "hold":
            return _finish(s, engine.hold_refused_run(s, run_id, message), artifact_root)
        cause: Literal["lease_lost"] | None = "lease_lost" if outcome == "lease_lost" else None
        return _finish(s, engine.fail_run(s, run_id, message, failure_kind=cause), artifact_root, client)
    updated = engine.drive_or_yield(
        s, run_id, llm_client=client, tools=tools, artifact_root=artifact_root, may_defer=_may_defer(row)
    )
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
    slots: Slots | None = None,
) -> list[engine.RunSummary]:
    """One worker pass: advance parked model jobs and MCP tasks, then drive queued runs. `cluster_reports` (the worker command passes
    `reportclusters.AutoRefresh`) then groups new problem reports and learnings. With `slots`, queued runs are handed to them
    instead of being driven inline."""
    client = llm_client or default_client()
    if slots is not None:  # reviews first: someone is waiting on them, and queued runs can be many
        slots.offer_reviews(review_queue.waiting(s), review_queue.claimed(s))
    busy = slots.busy() if slots is not None else set[int]()  # a slot finalises its own run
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
    touched.extend(
        _finish(s, row, artifact_root) for row in unfinished if row.id not in busy and not _superseded(s, row)
    )

    # Standalone terminal authoring runs whose domain finalization stayed `finalizing` (e.g., Flashtap outage).
    unfinished_authoring = list(
        s.scalars(
            select(AgentRun)
            .join(AuthoringRun, AuthoringRun.run_id == AgentRun.id)
            .where(
                AuthoringRun.status == authoring_runner.FINALIZING_STATUS,
                AgentRun.status.in_(engine.TERMINAL_STATUSES),
            )
        )
    )
    for row in unfinished_authoring:
        if row.id in busy or _superseded(s, row):
            continue
        try:
            touched.append(_finish(s, row, artifact_root))
        except Exception:
            logger.exception("retrying finalizing authoring run %s failed", row.id)
            s.rollback()

    resumed = engine.resume_waiting_runs(
        s, llm_client=client, tools_for_run=resolver, artifact_root=artifact_root, may_defer=_may_defer
    )
    touched.extend(_finish(s, r, artifact_root, client) for r in resumed)

    # A run whose driver was killed stays `running`: in a model call with a lapsed lease, or between calls with none and
    # untouched for longer than a lease lasts. Take both over from the checkpoint.
    now = datetime.datetime.now(datetime.UTC)
    queued = list(
        s.scalars(
            select(AgentRun)
            .where(
                or_(
                    and_(AgentRun.status == "queued", or_(AgentRun.not_before.is_(None), AgentRun.not_before <= now)),
                    and_(AgentRun.status == "running", AgentRun.lease_token.is_not(None), AgentRun.lease_until < now),
                    and_(
                        AgentRun.status == "running",
                        AgentRun.lease_token.is_(None),
                        AgentRun.updated < now - datetime.timedelta(seconds=engine.LEASE_SECONDS),
                    ),
                )
            )
            .order_by(
                case(
                    {name: n for n, name in enumerate(settings.PRIORITIES)},
                    value=AgentRun.priority,
                    else_=len(settings.PRIORITIES),
                ),
                AgentRun.id,
            )
        ).all()
    )
    for row in queued:
        if _is_stage_handover(s, row):
            continue
        if row.status == "running" and row.lease_token is None and not _safe_to_take(s, row):
            continue
        if slots is not None:
            slots.offer(row.id)
            continue
        try:
            tools = resolver(row)
        except mcp_client.McpError as e:
            touched.append(_finish(s, engine.fail_run(s, row.id, _mcp_failure(e)), artifact_root))
            continue
        updated = engine.drive_or_yield(
            s, row.id, llm_client=client, tools=tools, artifact_root=artifact_root, may_defer=_may_defer(row)
        )
        if updated is not None:
            touched.append(_finish(s, updated, artifact_root, client))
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
