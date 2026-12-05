"""Keel Core pipelines: wire deterministic Python stages and LLM agent stages in one durable `PipelineRun`.

This is how hybrid workloads like agentic vectorisation run: deterministic candidate generation / validation stages
live beside bounded VLM decision stages, sharing the same artifact store, database ledger, and batch parking."""

import datetime
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from strataagent import engine, llm
from strataagent.models import AgentRun, PipelineRun
from strataagent.tools import ToolGroup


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
        tools = stage.build_tools(data)
        if active_id is None:
            spec = stage.build_spec(data)
            run = engine.create_run(s, spec, pipeline_run_id=pr.id, stage_name=stage.name)
            pstate["active_run_id"] = run.id
            pr.state_json = json.dumps(pstate, sort_keys=True)
            s.commit()
            run = engine.drive_run(s, run.id, llm_client=llm_client, tools=tools, artifact_root=artifact_root)
        else:
            run = s.get(AgentRun, active_id)
            if run is None:  # pragma: no cover - defensive
                raise KeyError(f"Missing active run {active_id} for pipeline {pr.id}.")
            if run.status in ("waiting_llm", "waiting_tool"):
                run = engine.step_run(s, run.id, llm_client=llm_client, tools=tools, artifact_root=artifact_root)
            if run.status in ("queued", "running"):
                run = engine.drive_run(s, run.id, llm_client=llm_client, tools=tools, artifact_root=artifact_root)

        if run.status in ("waiting_llm", "waiting_tool", "waiting_human"):
            pr.status = "waiting"
            pr.updated = datetime.datetime.now(datetime.UTC)
            s.commit()
            return pr

        pstate["active_run_id"] = None
        outcome: dict[str, Any] = json.loads(run.outcome_json) if run.outcome_json else {}
        if run.status != "done":
            pr.status = run.status
            pr.output_json = json.dumps({"stage": stage.name, "run_id": run.id, "outcome": outcome})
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
