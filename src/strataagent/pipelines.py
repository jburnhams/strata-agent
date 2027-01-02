"""Keel Core pipelines: wire deterministic Python stages and LLM agent stages in one durable `PipelineRun`.

This is how hybrid workloads like agentic vectorisation run: deterministic candidate generation / validation stages
live beside bounded VLM decision stages, sharing the same artifact store, database ledger, and batch parking."""

import datetime
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import update
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

import strataagent.pipeline_observation as observation
from strataagent import engine, llm, spinoffs
from strataagent.mcp_client import McpError
from strataagent.models import AgentRun, PipelineRun
from strataagent.tools import PendingMcpTask, ToolGroup


@dataclass
class DeterministicStage:
    """A pure Python stage taking `(session, state_dict, artifact_root)` and returning updated state keys."""

    name: str
    fn: Callable[[Session, dict[str, Any], Path | None], dict[str, Any]]


RetryCause = Literal["budget_exhausted", "infra_failure", "lease_lost", "failed"]


class RetryPolicy(ApiModel):
    """The total attempts include the initial run."""

    max_attempts: int = Field(default=1, ge=1)
    on: tuple[RetryCause, ...] = ("budget_exhausted", "infra_failure", "lease_lost")


@dataclass
class StageStart:
    """How an agent stage's run begins when it is not from a blank conversation: the messages it starts with (an earlier run's conversation
    and then the new request), the system prompt that conversation was had under, and the state to carry over with it (`served_by`). With no
    messages the run starts from its spec's own, and only the state is added (`avoid`, the models it would rather not run on)."""

    messages: list[dict[str, Any]] | None = None
    system_prompt: str | None = None
    state: dict[str, Any] = field(default_factory=lambda: dict[str, Any]())
    # What the earlier run has on its row, when its conversation is carried on (`engine.create_run`).


@dataclass
class AgentStage:
    """An LLM stage whose `RunSpec` and `ToolGroup` are built from the current pipeline state."""

    name: str
    build_spec: Callable[[dict[str, Any]], engine.RunSpec]
    build_tools: Callable[[dict[str, Any]], ToolGroup]
    retry: RetryPolicy | None = None
    # Decides from the state, before any run exists, that this stage has nothing to do: a dict is stored as the stage's outcome exactly as a
    # run's would be, and None means run it. For stages that exist only in some runs (a second look, the groups of a large pull request).
    skip: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None
    # A run that ends in anything but `done` (after any retries) is recorded as the stage's outcome and the pipeline goes on, instead of stopping
    # with that status: for one of several stages whose siblings' results are still worth having. An infrastructure failure (the model service
    # was down or erroring) is not such a result: it stops the pipeline like an untolerated stage, so it is carried on from there (`reopen_failed`)
    # and, past that, asked again as a whole, instead of the review posting with a reviewer's part of the diff silently unread.
    tolerate: bool = False
    # Adds to a run's outcome what its tools recorded along the way (the findings `ReportFindings` kept), even when the run did not finish.
    collect: Callable[[Session, AgentRun, dict[str, Any]], dict[str, Any]] | None = None
    # Starts the stage's run from an earlier conversation instead of the stage's `initial_user_message`: None (or a hook that returns None) is the usual start.
    start: Callable[[Session, dict[str, Any]], StageStart | None] | None = None


PipelineStage = DeterministicStage | AgentStage


@dataclass
class Pipeline:
    """An ordered list of deterministic and agent stages."""

    name: str
    stages: list[PipelineStage]


def _validate_stages(pipeline: Pipeline) -> None:
    names = [stage.name for stage in pipeline.stages]
    if any(not name.strip() for name in names):
        raise ValueError("Every pipeline stage needs a non-empty name.")
    if len(names) != len(set(names)):
        raise ValueError("Every pipeline stage needs a unique name for durable observation.")


def start_pipeline(
    s: Session,
    pipeline: Pipeline,
    initial_input: dict[str, Any],
    *,
    llm_client: llm.LlmClient,
    artifact_root: Path | None = None,
    on_created: Callable[[PipelineRun], None] | None = None,
) -> PipelineRun:
    """Create a `PipelineRun` and advance it until it finishes, fails, or parks on a batched agent stage. `on_created` is called
    once the run exists and is committed, before any stage starts: a caller that must find the run again after a crash records it there."""
    _validate_stages(pipeline)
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
    if on_created is not None:
        on_created(pr)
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


def _retry_policy(state: dict[str, Any], stage: AgentStage) -> RetryPolicy | None:
    if "retry" not in state:
        return stage.retry
    return RetryPolicy.model_validate(state["retry"]) if state["retry"] is not None else None


def _attempts(state: dict[str, Any], run_id: int) -> list[int]:
    # Backfill the current attempt for pipeline rows written before attempt tracking.
    attempts: list[int] = state.setdefault("attempts", [run_id])
    return attempts


def _checkpoint_attempt(pr: PipelineRun, state: dict[str, Any], run: AgentRun) -> None:
    if observation.read(state).active_attempt_id is None:
        if run.stage_name is None:
            raise ValueError("A new pipeline attempt needs its agent stage identity.")
        observation.start(
            pr,
            state,
            stage=run.stage_name,
            index=pr.current_stage,
            kind="agent",
            cause="retry" if state.get("attempts") else "initial",
        )
    observation.attach_run(pr, state, run)
    state["attempts"].append(run.id)
    state["active_run_id"] = run.id
    pr.status = "waiting" if run.status == "waiting_tool" else "running"
    pr.output_json = None
    pr.state_json = json.dumps(state, sort_keys=True)
    pr.updated = datetime.datetime.now(datetime.UTC)


def replace_attempt(s: Session, pr: PipelineRun, previous: AgentRun, replacement: AgentRun) -> None:
    """Make `replacement` the stage's active attempt in place of `previous` (an approved action takes over from the
    run that asked for it). `previous` is then superseded, so the worker does not finalise it as the stage's result and
    the stage's outcome is the replacement's. The hand-over is recorded in `handovers` so it does not use up a retry
    attempt (`_tries`). Locked like every other attempt change, and refused unless `previous` is still the stage's
    active attempt, so a pipeline that retried or moved on is not pulled back. The caller commits; it must have loaded
    `pr` fresh (`populate_existing`)."""
    state: dict[str, Any] = json.loads(pr.state_json)
    if state.get("active_run_id") != previous.id or previous.stage_name is None:
        raise ValueError("The stage has moved on from the run that asked, so there is nothing to hand over.")
    if not _lock_checkpoint(s, pr):
        raise ValueError("The pipeline changed while this was handed over; ask again.")
    _attempts(state, previous.id)
    state.setdefault("handovers", []).append(replacement.id)
    _checkpoint_attempt(pr, state, replacement)


def _tries(state: dict[str, Any], attempts: list[int]) -> int:
    """Attempts that count against a retry policy: an approval's hand-over continues the attempt that asked."""
    return len([a for a in attempts if a not in state.get("handovers", [])])


def _interrupted_task(run: AgentRun) -> PendingMcpTask | None:
    interrupted = json.loads(run.state_json).get("interrupted_mcp_turn", {}).get("task")
    return PendingMcpTask.model_validate(interrupted) if interrupted else None


def _block_retry(pr: PipelineRun, state: dict[str, Any], run: AgentRun, error: str, task: PendingMcpTask) -> None:
    state["active_run_id"] = None
    pr.status = "blocked"
    pr.state_json = json.dumps(state, sort_keys=True)
    pr.updated = datetime.datetime.now(datetime.UTC)
    pr.output_json = json.dumps(
        {
            "stage": run.stage_name,
            "run_id": run.id,
            "error": error,
            "server": task.server,
            "tool": task.tool,
            "task_id": task.task_id,
        }
    )


def _retry_task(s: Session, pr: PipelineRun, state: dict[str, Any], previous: AgentRun, task: PendingMcpTask) -> None:
    """Park a new attempt on the interrupted attempt's handle. Both retry paths (policy and explicit) go through here."""
    # A second interruption of the same call (same tool and arguments) blocks, even if the attempt cap has room left.
    # This check runs before `retried_run_id` is set, so a repeat call for the first interrupted attempt stays a no-op.
    attempts = _attempts(state, previous.id)
    if time.time() < task.deadline and len(attempts) >= 2:
        prior = s.get(AgentRun, attempts[-2])
        prior_task = _interrupted_task(prior) if prior else None
        if prior_task and (prior_task.server, prior_task.tool, prior_task.arguments_digest) == (
            task.server,
            task.tool,
            task.arguments_digest,
        ):
            _block_retry(pr, state, previous, "repeated_infra_failure", task)
            return
    state["retried_run_id"] = previous.id
    if time.time() >= task.deadline:
        _block_retry(pr, state, previous, "expired_task_handle", task)
        return
    _checkpoint_attempt(pr, state, engine.inherit_interrupted_task(s, previous))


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
    task = engine.pending_mcp_task(previous) or _interrupted_task(previous)
    if task is None:
        s.rollback()
        raise ValueError("The interrupted attempt has no acknowledged MCP task to follow.")
    attempts = _attempts(state, previous.id)
    policy = _retry_policy(state, stage)
    if policy is not None and _tries(state, attempts) >= policy.max_attempts:
        s.rollback()
        raise ValueError("The stage has reached its attempt limit.")
    state["retry"] = policy.model_dump(mode="json") if policy else None

    engine.fail_run(s, previous.id, "Pipeline attempt interrupted", commit=False)
    if observation.read(state).active_attempt_id is not None or observation.OBSERVATION_KEY not in state:
        # A prior driver may already have finished this attempt while blocking
        # its task retry; an explicit retry must not finish that history twice.
        observation.attach_run(pr, state, previous)
        observation.finish(
            pr,
            state,
            stage=previous.stage_name or "",
            index=pr.current_stage,
            kind="agent",
            disposition="interrupted",
            pointer=f"agent_runs[{previous.id}].outcome_json",
            outcome=json.loads(previous.outcome_json or "{}"),
            error="Pipeline attempt interrupted",
        )
        state = json.loads(pr.state_json)
    _retry_task(s, pr, state, previous, task)
    s.commit()
    return advance_pipeline(s, pr.id, pipeline, llm_client=llm_client, artifact_root=artifact_root)


MAX_RESUMES = (
    3  # how many times a failed pipeline is carried on from where it stopped before it is left to a full retry
)


def resumable_failure(s: Session, pr: PipelineRun, pipeline: Pipeline) -> bool:
    """A pipeline that stopped on a failure, at a stage it can carry on from: a deterministic stage that raised (a post that GitHub refused),
    or an agent stage whose run failed. Not one that is done, blocked or waiting, nor one already carried on `MAX_RESUMES` times."""
    if pr.status != "failed" or pr.pipeline_name != pipeline.name or pr.current_stage >= len(pipeline.stages):
        return False
    state: dict[str, Any] = json.loads(pr.state_json)
    if int(state.get("resumes", 0)) >= MAX_RESUMES:
        return False
    output: dict[str, Any] = json.loads(pr.output_json or "{}")
    stage = pipeline.stages[pr.current_stage]
    if isinstance(stage, DeterministicStage):
        return output.get("stage") == stage.name and "run_id" not in output
    previous = s.get(AgentRun, int(output["run_id"])) if output.get("run_id") else None
    return previous is not None and previous.pipeline_run_id == pr.id and previous.status == "failed"


def reopen_failed(
    s: Session,
    pipeline_run_id: int,
    pipeline: Pipeline,
    *,
    llm_client: llm.LlmClient,
    artifact_root: Path | None = None,
    may_defer: bool = False,
) -> PipelineRun:
    """Carry a pipeline that failed on from the stage it failed at, not from the start.

    A deterministic stage (a review's post) is simply run again with the data the stages before it left. An agent stage (the review) is
    continued: a new run takes over the failed one's conversation (`engine.continue_run`), as a hand-over that uses no retry of the
    stage's policy. Locked like every other attempt change; refused (the pipeline is returned as it was) when it is not resumable or another
    driver got there first."""
    pr = s.get_one(PipelineRun, pipeline_run_id, populate_existing=True)
    if not resumable_failure(s, pr, pipeline) or not _lock_checkpoint(s, pr):
        s.rollback()
        return s.get_one(PipelineRun, pipeline_run_id)
    state: dict[str, Any] = json.loads(pr.state_json)
    output: dict[str, Any] = json.loads(pr.output_json or "{}")
    state["resumes"] = int(state.get("resumes", 0)) + 1
    if output.get("run_id"):
        previous = s.get_one(AgentRun, int(output["run_id"]), populate_existing=True)
        _attempts(state, previous.id)
        replacement = engine.continue_run(s, previous, commit=False)
        state.setdefault("handovers", []).append(replacement.id)
        _checkpoint_attempt(pr, state, replacement)
    else:
        pr.state_json = json.dumps(state, sort_keys=True)
        pr.status = "running"
        pr.output_json = None
        pr.updated = datetime.datetime.now(datetime.UTC)
    s.commit()
    return advance_pipeline(s, pr.id, pipeline, llm_client=llm_client, artifact_root=artifact_root, may_defer=may_defer)


def _schedule_retry(
    s: Session, pr: PipelineRun, state: dict[str, Any], stage: AgentStage, run: AgentRun, outcome: dict[str, Any]
) -> bool:
    policy = _retry_policy(state, stage)
    cause = outcome.get("failure_kind") or run.status
    if policy is None or cause not in policy.on:
        return False
    state["retry"] = policy.model_dump(mode="json")
    attempts = _attempts(state, run.id)
    if _tries(state, attempts) >= policy.max_attempts:
        return False

    task = _interrupted_task(run)
    if any(
        task is None or (item["server"], item["task_id"]) != (task.server, task.task_id)
        for item in outcome.get("unknown_tasks", [])
    ):
        return False
    if task is not None and stage.tolerate:
        return False  # a tolerated stage never blocks the pipeline, and a task retry can (expired handle): it is recorded instead
    if task is not None:
        # Only an explicitly classified interruption can pass the policy check above.
        _retry_task(s, pr, state, run, task)
    else:
        old = json.loads(run.state_json)
        messages = old["messages"]
        engine.cancel_summary(old)  # the note below would bury a summary request where nothing could take it back
        messages.append(
            {
                "role": "user",
                "content": "This is a new stage attempt. Check the prior results and continue from the work already completed.",
            }
        )
        retry = engine.create_run(
            s,
            engine.RunSpec.model_validate_json(run.spec_json),
            pipeline_run_id=pr.id,
            stage_name=stage.name,
            initial_messages=messages,
            effective_system_prompt=old.get("effective_system_prompt"),
            commit=False,
        )
        retry_state = json.loads(retry.state_json)
        if engine.MCP_SNAPSHOTS_KEY in old:
            retry_state[engine.MCP_SNAPSHOTS_KEY] = old[engine.MCP_SNAPSHOTS_KEY]
        engine.carry_context(
            old, retry_state
        )  # a review that moved up the model ladder is retried on the model it had reached
        retry.state_json = json.dumps(retry_state)
        _checkpoint_attempt(pr, state, retry)
    return True


def advance_pipeline(
    s: Session,
    pipeline_run_id: int,
    pipeline: Pipeline,
    *,
    llm_client: llm.LlmClient,
    artifact_root: Path | None = None,
    may_defer: bool = False,
) -> PipelineRun:
    """Advance or resume a `PipelineRun` from its current stage."""
    pr = s.get(PipelineRun, pipeline_run_id)
    if pr is None:
        raise KeyError(f"There is no pipeline run {pipeline_run_id}.")
    if pr.status in engine.TERMINAL_STATUSES:
        return pr
    _validate_stages(pipeline)

    pstate: dict[str, Any] = json.loads(pr.state_json)
    data: dict[str, Any] = dict(pstate.get("data") or {})

    while pr.current_stage < len(pipeline.stages):
        stage = pipeline.stages[pr.current_stage]
        if pstate.get("waiting_on"):
            # The stage's run ended `blocked` on work it spun off (`spinoffs.py`): wait for it, or start the next attempt.
            if not _lock_checkpoint(s, pr) or json.loads(pr.state_json) != pstate:
                s.rollback()  # another driver is resuming this stage; two attempts must not be created
                return s.get_one(PipelineRun, pipeline_run_id)
            resumed = spinoffs.resume_run(s, pr, pstate)
            if resumed is None:
                pr.state_json = json.dumps(pstate, sort_keys=True)
                pr.updated = datetime.datetime.now(datetime.UTC)
                s.commit()
                return pr
            _attempts(pstate, resumed.id)
            # A hand-over, like an approval's: the stage did not fail, so this attempt uses none of its retries.
            pstate.setdefault("handovers", []).append(resumed.id)
            _checkpoint_attempt(pr, pstate, resumed)
            s.commit()
            pstate = json.loads(pr.state_json)
            data = dict(pstate.get("data") or {})
        if isinstance(stage, DeterministicStage):
            interrupted = observation.read(pstate).active_attempt_id is not None
            if interrupted:
                observation.finish(
                    pr,
                    pstate,
                    stage=stage.name,
                    index=pr.current_stage,
                    kind="deterministic",
                    disposition="interrupted",
                    pointer="pipeline_runs.output_json",
                    error="The previous invocation stopped before its stage checkpoint.",
                )
                pstate = json.loads(pr.state_json)
            observation.start(
                pr,
                pstate,
                stage=stage.name,
                index=pr.current_stage,
                kind="deterministic",
                cause="retry" if interrupted else "resume" if stage.name in data else "initial",
            )
            # A durable start distinguishes an interrupted deterministic call
            # from one which was never reached.
            pr.updated = datetime.datetime.now(datetime.UTC)
            s.commit()
            try:
                updates = stage.fn(s, {**data, "pipeline_run_id": pr.id}, artifact_root)
            except Exception as e:
                observation.finish(
                    pr,
                    pstate,
                    stage=stage.name,
                    index=pr.current_stage,
                    kind="deterministic",
                    disposition="failed",
                    pointer="pipeline_runs.output_json",
                    error=str(e),
                )
                pr.status = "failed"
                pr.output_json = json.dumps({"stage": stage.name, "error": str(e)})
                pr.updated = datetime.datetime.now(datetime.UTC)
                s.commit()
                return pr
            data.update(updates)
            pstate["data"] = data
            pr.current_stage += 1
            observation.finish(
                pr,
                pstate,
                stage=stage.name,
                index=pr.current_stage - 1,
                kind="deterministic",
                disposition="completed",
                outcome=updates,
                pointer=f"pipeline_runs.state_json#/data[{','.join(sorted(updates))}]",
            )
            pr.updated = datetime.datetime.now(datetime.UTC)
            s.commit()
            continue

        # AgentStage: start a new run or resume the active parked run for this stage.
        active_id: int | None = pstate.get("active_run_id")
        if active_id is None and stage.skip is not None:
            skipped = stage.skip(data)
            if skipped is not None:
                observation.start(pr, pstate, stage=stage.name, index=pr.current_stage, kind="agent", cause="skip")
                data[stage.name] = skipped
                pstate["data"] = data
                pr.current_stage += 1
                observation.finish(
                    pr,
                    pstate,
                    stage=stage.name,
                    index=pr.current_stage - 1,
                    kind="agent",
                    disposition="skipped",
                    outcome=skipped,
                    pointer=f"pipeline_runs.state_json#/data/{stage.name}",
                )
                pr.updated = datetime.datetime.now(datetime.UTC)
                s.commit()
                continue
        if active_id is None:
            tools = stage.build_tools(data)
            if not _lock_checkpoint(s, pr) or pr.state_json != json.dumps(pstate, sort_keys=True):
                s.rollback()
                return s.get_one(PipelineRun, pipeline_run_id)
            spec = stage.build_spec(data)
            begin = stage.start(s, data) if stage.start is not None else None
            run = engine.create_run(
                s,
                spec,
                pipeline_run_id=pr.id,
                stage_name=stage.name,
                initial_messages=begin.messages if begin is not None else None,
                effective_system_prompt=begin.system_prompt if begin is not None else None,
                commit=False,
            )
            if begin is not None and begin.state:
                carried_state: dict[str, Any] = json.loads(run.state_json)
                carried_state.update(begin.state)
                run.state_json = json.dumps(carried_state)
            pstate["retry"] = stage.retry.model_dump(mode="json") if stage.retry else None
            pstate["attempts"] = []
            _checkpoint_attempt(pr, pstate, run)
            s.commit()
            drove = engine.drive_or_yield(
                s, run.id, llm_client=llm_client, tools=tools, artifact_root=artifact_root, may_defer=may_defer
            )
            if drove is None:
                # Another driver holds the new attempt; it owns the next step and this advance stops here.
                return s.get_one(PipelineRun, pipeline_run_id)
            run = drove
        else:
            run = s.get(AgentRun, active_id)
            if run is None:  # pragma: no cover - defensive
                raise KeyError(f"Missing active run {active_id} for pipeline {pr.id}.")
            if observation.OBSERVATION_KEY not in pstate:
                observation.attach_run(pr, pstate, run)
                pr.updated = datetime.datetime.now(datetime.UTC)
                s.commit()
                pstate = json.loads(pr.state_json)
            if not engine.parked(run) and run.status in ("queued", "running", "waiting_llm", "waiting_tool"):
                pending = engine.pending_mcp_task(run)
                inherited = pending is not None and "interrupted_attempt" in json.loads(run.state_json)
                try:
                    # Reaching the original deadline must block even when tool discovery is unavailable.
                    tools = ToolGroup([]) if pending and time.time() >= pending.deadline else stage.build_tools(data)
                except McpError:
                    if not inherited:
                        raise
                    return pr
                drove = engine.drive_or_yield(
                    s, run.id, llm_client=llm_client, tools=tools, artifact_root=artifact_root, may_defer=may_defer
                )
                if drove is None:
                    return s.get_one(PipelineRun, pipeline_run_id)
                run = drove

        # An interrupted attempt may have been replaced while its runner was returning from a poll.
        if not _lock_checkpoint(s, pr) or json.loads(pr.state_json).get("active_run_id") != run.id:
            s.rollback()
            return s.get_one(PipelineRun, pipeline_run_id)

        if run.status in ("waiting_llm", "waiting_tool", "waiting_human") or (
            run.status == "queued" and run.not_before is not None  # put back for plan allowance (run-spec §3f)
        ):
            pr.status = "waiting"
            pr.updated = datetime.datetime.now(datetime.UTC)
            s.commit()
            return pr

        pstate["active_run_id"] = None
        if run.status in engine.TERMINAL_STATUSES and spinoffs.after_run(s, pr, pstate, run):
            s.commit()
            return pr
        outcome: dict[str, Any] = json.loads(run.outcome_json) if run.outcome_json else {}
        if stage.collect is not None:
            outcome = stage.collect(s, run, outcome)
        if run.status != "done":
            outcome = {**outcome, "status": run.status}
        interrupted = "interrupted_attempt" in json.loads(run.state_json)
        tolerated = (
            run.status != "done"
            and stage.tolerate
            and not interrupted
            and outcome.get("failure_kind") != "infra_failure"
        )
        if run.status != "done":
            outcome["tolerated"] = tolerated
        observation.finish(
            pr,
            pstate,
            stage=stage.name,
            index=pr.current_stage,
            kind="agent",
            disposition=(
                "completed"
                if run.status == "done"
                else "tolerated"
                if tolerated
                else "interrupted"
                if interrupted
                else "failed"
            ),
            outcome=outcome,
            pointer=f"agent_runs[{run.id}].outcome_json",
            error="" if run.status == "done" else str(outcome.get("error") or run.status),
        )
        pstate = json.loads(pr.state_json)
        if run.status != "done" and _schedule_retry(s, pr, pstate, stage, run, outcome):
            s.commit()
            if pr.status == "blocked":
                return pr
            continue
        if run.status != "done" and not tolerated:
            pr.status = run.status
            output = {"stage": stage.name, "run_id": run.id, "outcome": outcome}
            if outcome.get("error") == "expired_task_handle":
                output.update({key: outcome[key] for key in ("error", "server", "tool", "task_id")})
            pr.output_json = json.dumps(output)
            pr.state_json = json.dumps(pstate, sort_keys=True)
            pr.updated = datetime.datetime.now(datetime.UTC)
            s.commit()
            return pr

        pstate.setdefault("stage_attempts", {})[str(pr.current_stage)] = _attempts(pstate, run.id)
        for key in ("retry", "attempts", "dependency_attempts"):
            pstate.pop(key, None)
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
