"""Durable, versioned lifecycle observation for every kind of pipeline stage.

Agent runs and their events remain the conversation/tool ledger.  This module
only joins those runs to the otherwise invisible deterministic-stage lifecycle,
inside the same ``PipelineRun.state_json`` checkpoints as the work it describes.
"""

import datetime
import hashlib
import json
from typing import Any, Literal

from pydantic import Field
from strata_python.contracts import ApiModel

from strataagent.models import AgentRun, PipelineRun

OBSERVATION_KEY = "pipeline_observation"
OBSERVATION_VERSION = 1
SNAPSHOT_BYTES = 8192
StageKind = Literal["deterministic", "agent"]
StageDisposition = Literal["running", "completed", "tolerated", "skipped", "failed", "interrupted"]


class Reference(ApiModel):
    """A digest of the complete value and, when small enough, its JSON snapshot."""

    pointer: str
    sha256: str
    value: Any = None
    truncated: bool = False
    # True when the value was too large to keep and the pointer names a place that later stages may overwrite:
    # the digest still identifies the captured value, but the pointer may no longer resolve to it.
    mutable: bool = False


class StageAttempt(ApiModel):
    attempt_id: str
    stage: str
    stage_index: int
    ordinal: int
    kind: StageKind
    cause: str
    disposition: StageDisposition
    started_at: datetime.datetime
    finished_at: datetime.datetime | None = None
    agent_run_ids: list[int] = Field(default_factory=lambda: [])
    input: Reference | None = None
    result: Reference | None = None
    error: str = ""
    tolerated: bool = False


class Observation(ApiModel):
    version: int = OBSERVATION_VERSION
    active_attempt_id: str | None = None
    complete: bool = True
    attempts: list[StageAttempt] = Field(default_factory=lambda: [])


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _dump(pr: PipelineRun, state: dict[str, Any], observed: Observation) -> None:
    state[OBSERVATION_KEY] = observed.model_dump(mode="json")
    pr.state_json = json.dumps(state, sort_keys=True)


def _reference(pointer: str, value: Any) -> Reference:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    encoded = canonical.encode()
    # Large diffs and conversations already have durable domain records.  Do not
    # duplicate them in every attempt; retain their digest and durable pointer.
    return Reference(
        pointer=pointer,
        sha256=hashlib.sha256(encoded).hexdigest(),
        value=value if len(encoded) <= SNAPSHOT_BYTES else None,
        truncated=len(encoded) > SNAPSHOT_BYTES,
        mutable=len(encoded) > SNAPSHOT_BYTES and pointer.startswith("pipeline_runs.state_json"),
    )


def read(state: dict[str, Any]) -> Observation:
    """Validate stored observation; absence means an explicitly legacy pipeline."""
    raw = state.get(OBSERVATION_KEY)
    if raw is None:
        if state.get("pipeline_active_attempt") is not None:
            raise ValueError("Unsupported pre-capture active attempt marker.")
        return Observation()
    observed = Observation.model_validate_json(json.dumps(raw), strict=True)
    if observed.version != OBSERVATION_VERSION:
        raise ValueError(
            f"Unsupported pipeline observation version {observed.version}; expected {OBSERVATION_VERSION}."
        )
    attempt_ids: set[str] = set()
    stage_ordinals: dict[tuple[int, str], int] = {}
    running: list[str] = []
    previous_started: datetime.datetime | None = None
    for attempt in observed.attempts:
        if attempt.attempt_id in attempt_ids:
            raise ValueError(f"Duplicate pipeline attempt ID {attempt.attempt_id!r}.")
        attempt_ids.add(attempt.attempt_id)
        key = (attempt.stage_index, attempt.stage)
        expected_stage_ordinal = stage_ordinals.get(key, 0) + 1
        if attempt.ordinal != expected_stage_ordinal:
            raise ValueError(f"Out-of-order attempt for stage {attempt.stage!r}: expected {expected_stage_ordinal}.")
        stage_ordinals[key] = attempt.ordinal
        if previous_started is not None and attempt.started_at < previous_started:
            raise ValueError("Pipeline attempts are not in start-time order.")
        previous_started = attempt.started_at
        if len(attempt.agent_run_ids) != len(set(attempt.agent_run_ids)):
            raise ValueError(f"Duplicate agent-run link in attempt {attempt.attempt_id!r}.")
        if attempt.kind == "deterministic" and attempt.agent_run_ids:
            raise ValueError("A deterministic stage cannot have agent-run links.")
        if attempt.disposition == "running":
            if attempt.finished_at is not None:
                raise ValueError("A running attempt cannot have a finish time.")
            running.append(attempt.attempt_id)
        elif attempt.finished_at is None or attempt.finished_at < attempt.started_at:
            raise ValueError(f"Attempt {attempt.attempt_id!r} has no valid finish time.")
    if len(running) > 1 or running != ([observed.active_attempt_id] if observed.active_attempt_id else []):
        raise ValueError("The active attempt must be the sole running attempt.")
    return observed


def _active(observed: Observation, stage: str, index: int, kind: StageKind) -> StageAttempt:
    if observed.active_attempt_id is None:
        raise ValueError(f"No active attempt for stage {stage!r}.")
    matches = [attempt for attempt in observed.attempts if attempt.attempt_id == observed.active_attempt_id]
    if len(matches) != 1:
        raise ValueError(f"No unique durable active attempt for stage {stage!r}.")
    attempt = matches[0]
    if (attempt.stage, attempt.stage_index, attempt.kind) != (stage, index, kind):
        raise ValueError(f"The active attempt is not {kind} stage {stage!r} at index {index}.")
    return attempt


def require_active(state: dict[str, Any], stage: str, index: int, kind: StageKind) -> StageAttempt:
    return _active(read(state), stage, index, kind)


def start(
    pr: PipelineRun,
    state: dict[str, Any],
    *,
    stage: str,
    index: int,
    kind: StageKind,
    cause: str,
    started_at: datetime.datetime | None = None,
) -> StageAttempt:
    """Commit an identity derived from durable run/stage identity, never call order alone."""
    observed = read(state)
    if observed.active_attempt_id is not None:
        raise ValueError("Cannot start a stage while another attempt is active.")
    if not stage.strip() or not pr.id:
        raise ValueError("A persisted pipeline and a non-empty stage name are required.")
    if OBSERVATION_KEY not in state and index > 0:
        # A pipeline that already ran stages before capture existed cannot be reconstructed: its history is
        # incomplete, and stays so however many later attempts are recorded.
        observed.complete = False
    prior = [attempt for attempt in observed.attempts if (attempt.stage_index, attempt.stage) == (index, stage)]
    ordinal = len(prior) + 1
    identity = f"{pr.id}:{index}:{stage}:{ordinal}"
    started = started_at or _now()
    if started.tzinfo is None:
        started = started.replace(tzinfo=datetime.UTC)
    attempt = StageAttempt(
        attempt_id=hashlib.sha256(identity.encode()).hexdigest()[:24],
        stage=stage,
        stage_index=index,
        ordinal=ordinal,
        kind=kind,
        cause=cause if cause != "initial" or not prior else "retry",
        disposition="running",
        started_at=started.astimezone(datetime.UTC),
        input=_reference("pipeline_runs.state_json#/data", state.get("data", {})),
    )
    observed.attempts.append(attempt)
    observed.active_attempt_id = attempt.attempt_id
    _dump(pr, state, observed)
    return attempt


def attach_run(pr: PipelineRun, state: dict[str, Any], run: AgentRun) -> None:
    """Attach a new run/hand-over, or explicitly backfill one pre-capture active run."""
    if run.stage_name is None or run.pipeline_run_id != pr.id:
        raise ValueError("An observed agent run must name its stage and belong to this pipeline.")
    observed = read(state)
    if observed.active_attempt_id is None:
        # Only an entirely pre-capture run may be backfilled.  A gap after any
        # captured attempt is corrupt history, not a licence to invent timestamps.
        if OBSERVATION_KEY in state or observed.attempts:
            raise ValueError(f"Missing active attempt for agent stage {run.stage_name!r}.")
        start(
            pr,
            state,
            stage=run.stage_name,
            index=pr.current_stage,
            kind="agent",
            cause="legacy_resume",
            started_at=run.created,
        )
        observed = read(state)
        observed.complete = False  # earlier, pre-capture stages cannot be reconstructed
        _dump(pr, state, observed)
    attempt = _active(observed, run.stage_name, pr.current_stage, "agent")
    if run.id not in attempt.agent_run_ids:
        attempt.agent_run_ids.append(run.id)
    _dump(pr, state, observed)


def finish(
    pr: PipelineRun,
    state: dict[str, Any],
    *,
    stage: str,
    index: int,
    kind: StageKind,
    disposition: StageDisposition,
    pointer: str,
    outcome: dict[str, Any] | None = None,
    error: str = "",
) -> None:
    observed = read(state)
    if disposition == "running":
        raise ValueError("An attempt cannot finish as running.")
    attempt = _active(observed, stage, index, kind)
    finished = _now()
    attempt.disposition = disposition
    attempt.finished_at = max(finished, attempt.started_at)
    attempt.result = _reference(pointer, outcome if outcome is not None else {})
    attempt.error = error[:8000]
    attempt.tolerated = bool(outcome and outcome.get("tolerated", False))
    observed.active_attempt_id = None
    _dump(pr, state, observed)


def to_archive(state: dict[str, Any]) -> Observation:
    """Export the typed observation; missing legacy history is explicitly incomplete."""
    observed = read(state)
    return observed.model_copy(update={"complete": OBSERVATION_KEY in state and observed.complete})
