"""Keel Core pipelines: wire deterministic Python stages and LLM agent stages in one durable `PipelineRun`.

This is how hybrid workloads like agentic vectorisation run: deterministic candidate generation / validation stages
live beside bounded VLM decision stages, sharing the same artifact store, database ledger, and batch parking."""

import datetime
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from strataagent import engine, llm
from strataagent.mcp_client import McpError
from strataagent.models import AgentRun, PipelineRun
from strataagent.tools import PendingMcpTask, ToolGroup


@dataclass
class DeterministicStage:
    """A pure Python stage taking `(session, state_dict, artifact_root)` and returning updated state keys."""

    name: str
    fn: Callable[[Session, dict[str, Any], Path | None], dict[str, Any]]


@dataclass
class AgentStage:
    """An LLM stage whose `RunSpec` and `ToolGroup` are built from the current pipeline state."""

    name: str
    build_spec: Callable[[dict[str, Any]], engine.RunSpec]
    build_tools: Callable[[dict[str, Any]], ToolGroup]


PipelineStage = DeterministicStage | AgentStage


@dataclass
class Pipeline:
    """An ordered list of deterministic and agent stages."""

    name: str
    stages: list[PipelineStage]


def start_pipeline(
    s: Session,
    pipeline: Pipeline,
    initial_input: dict[str, Any],
    *,
    llm_client: llm.LlmClient,
    artifact_root: Path | None = None,
) -> PipelineRun:
    """Create a `PipelineRun` and advance it until it finishes, fails, or parks on a batched agent stage."""
    now = datetime.datetime.now(datetime.UTC)
    pr = PipelineRun(
        pipeline_name=pipeline.name,
        status="running",
        current_stage=0,
        input_json=json.dumps(initial_input, sort_keys=True),
        state_json=json.dumps({"data": dict(initial_input), "active_run_id": None}, sort_keys=True),
        output_json=None,
        created=now,
        updated=now,
    )
    s.add(pr)
    s.commit()
    return advance_pipeline(s, pr.id, pipeline, llm_client=llm_client, artifact_root=artifact_root)


def _lock_checkpoint(s: Session, pr: PipelineRun) -> bool:
    # A no-op update locks the checkpoint on both SQLite and Postgres.
    return (
        s.scalars(
            update(PipelineRun)
            .where(PipelineRun.id == pr.id, PipelineRun.state_json == pr.state_json, PipelineRun.status == pr.status)
            .values(updated=PipelineRun.updated)
            .returning(PipelineRun.id)
        ).first()
        is not None
    )


def retry_interrupted_stage(
    s: Session,
    pipeline_run_id: int,
    pipeline: Pipeline,
    *,
    interrupted_run_id: int,
    llm_client: llm.LlmClient,
    artifact_root: Path | None = None,
) -> PipelineRun:
    """Replace a confirmed interrupted attempt with a retry of the same stage and acknowledged task."""
    pr = s.get_one(PipelineRun, pipeline_run_id)
    if pr.pipeline_name != pipeline.name:
        raise ValueError("The pipeline definition does not match this run.")
    if not _lock_checkpoint(s, pr):
        s.rollback()
        return s.get_one(PipelineRun, pipeline_run_id)
    state = json.loads(pr.state_json)
    if state.get("retried_run_id") == interrupted_run_id:
        s.rollback()
        return pr
    previous = s.get_one(AgentRun, interrupted_run_id, populate_existing=True)
    output = json.loads(pr.output_json or "{}")
    if (
        interrupted_run_id not in (state.get("active_run_id"), output.get("run_id"))
        or previous.pipeline_run_id != pr.id
        or pr.current_stage >= len(pipeline.stages)
        or not isinstance(stage := pipeline.stages[pr.current_stage], AgentStage)
        or previous.stage_name != stage.name
    ):
        s.rollback()
        raise ValueError("The interrupted run is not the current agent stage attempt.")

    claimed = s.scalars(
        update(AgentRun)
        .where(
            AgentRun.id == previous.id, AgentRun.status == previous.status, AgentRun.state_json == previous.state_json
        )
        .values(updated=AgentRun.updated)
        .returning(AgentRun.id)
    ).first()
    if claimed is None:
        s.rollback()
        return s.get_one(PipelineRun, pipeline_run_id)
    run_state = json.loads(previous.state_json)
    interrupted = run_state.get("interrupted_mcp_turn", {})
    task = engine.pending_mcp_task(previous)
    if task is None and previous.status == "blocked" and interrupted.get("task"):
        task = PendingMcpTask.model_validate(interrupted["task"])
    if task is None:
        s.rollback()
        raise ValueError("The interrupted attempt has no acknowledged MCP task to follow.")

    engine.fail_run(s, previous.id, "Pipeline attempt interrupted", commit=False)
    state["retried_run_id"] = previous.id
    pr.updated = datetime.datetime.now(datetime.UTC)
    if time.time() >= task.deadline:
        pr.status = "blocked"
        state["active_run_id"] = None
        pr.state_json = json.dumps(state, sort_keys=True)
        pr.output_json = json.dumps(
            {
                "stage": stage.name,
                "run_id": previous.id,
                "error": "expired_task_handle",
                "server": task.server,
                "tool": task.tool,
                "task_id": task.task_id,
            }
        )
        s.commit()
        return pr

    retry = engine.inherit_interrupted_task(s, previous)
    state["active_run_id"] = retry.id
    pr.status = "waiting"
    pr.state_json = json.dumps(state, sort_keys=True)
    pr.output_json = None
    s.commit()
    return advance_pipeline(s, pr.id, pipeline, llm_client=llm_client, artifact_root=artifact_root)


def advance_pipeline(
    s: Session,
    pipeline_run_id: int,
    pipeline: Pipeline,
    *,
    llm_client: llm.LlmClient,
    artifact_root: Path | None = None,
) -> PipelineRun:
    """Advance or resume a `PipelineRun` from its current stage."""
    pr = s.get(PipelineRun, pipeline_run_id)
    if pr is None:
        raise KeyError(f"There is no pipeline run {pipeline_run_id}.")
    if pr.status in engine.TERMINAL_STATUSES:
        return pr

    pstate: dict[str, Any] = json.loads(pr.state_json)
    data: dict[str, Any] = dict(pstate.get("data") or {})

    while pr.current_stage < len(pipeline.stages):
        stage = pipeline.stages[pr.current_stage]
        if isinstance(stage, DeterministicStage):
            try:
                updates = stage.fn(s, dict(data), artifact_root)
            except Exception as e:
                pr.status = "failed"
                pr.output_json = json.dumps({"stage": stage.name, "error": str(e)})
                pr.updated = datetime.datetime.now(datetime.UTC)
                s.commit()
                return pr
            data.update(updates)
            pstate["data"] = data
            pr.current_stage += 1
            pr.state_json = json.dumps(pstate, sort_keys=True)
            pr.updated = datetime.datetime.now(datetime.UTC)
            s.commit()
            continue

        # AgentStage: start a new run or resume the active parked run for this stage.
        active_id: int | None = pstate.get("active_run_id")
        if active_id is None:
            tools = stage.build_tools(data)
            if not _lock_checkpoint(s, pr) or pr.state_json != json.dumps(pstate, sort_keys=True):
                s.rollback()
                return s.get_one(PipelineRun, pipeline_run_id)
            spec = stage.build_spec(data)
            run = engine.create_run(s, spec, pipeline_run_id=pr.id, stage_name=stage.name, commit=False)
            pstate["active_run_id"] = run.id
            pr.state_json = json.dumps(pstate, sort_keys=True)
            s.commit()
            run = engine.drive_run(s, run.id, llm_client=llm_client, tools=tools, artifact_root=artifact_root)
        else:
            run = s.get(AgentRun, active_id)
            if run is None:  # pragma: no cover - defensive
                raise KeyError(f"Missing active run {active_id} for pipeline {pr.id}.")
            if run.status in ("queued", "running", "waiting_llm", "waiting_tool"):
                pending = engine.pending_mcp_task(run)
                inherited = pending is not None and "interrupted_attempt" in json.loads(run.state_json)
                try:
                    # Reaching the original deadline must block even when tool discovery is unavailable.
                    tools = (
                        ToolGroup([])
                        if pending and inherited and time.time() >= pending.deadline
                        else stage.build_tools(data)
                    )
                except McpError:
                    if not inherited:
                        raise
                    return pr
                run = engine.drive_run(s, run.id, llm_client=llm_client, tools=tools, artifact_root=artifact_root)

        # An interrupted attempt may have been replaced while its runner was returning from a poll.
        if not _lock_checkpoint(s, pr) or json.loads(pr.state_json).get("active_run_id") != run.id:
            s.rollback()
            return s.get_one(PipelineRun, pipeline_run_id)

        if run.status in ("waiting_llm", "waiting_tool", "waiting_human"):
            pr.status = "waiting"
            pr.updated = datetime.datetime.now(datetime.UTC)
            s.commit()
            return pr

        pstate["active_run_id"] = None
        outcome: dict[str, Any] = json.loads(run.outcome_json) if run.outcome_json else {}
        if run.status != "done":
            pr.status = run.status
            output = {"stage": stage.name, "run_id": run.id, "outcome": outcome}
            if outcome.get("error") == "expired_task_handle":
                output.update({key: outcome[key] for key in ("error", "server", "tool", "task_id")})
            pr.output_json = json.dumps(output)
            pr.state_json = json.dumps(pstate, sort_keys=True)
            pr.updated = datetime.datetime.now(datetime.UTC)
            s.commit()
            return pr

        data[stage.name] = outcome
        pstate["data"] = data
        pr.current_stage += 1
        pr.state_json = json.dumps(pstate, sort_keys=True)
        pr.updated = datetime.datetime.now(datetime.UTC)
        s.commit()

    pr.status = "done"
    pr.output_json = json.dumps(data, sort_keys=True)
    pr.updated = datetime.datetime.now(datetime.UTC)
    s.commit()
    return pr
