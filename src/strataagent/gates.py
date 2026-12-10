"""The single-owner approval edge for vectorisation pipelines."""

import datetime as dt
import json
from typing import Literal, cast

from pydantic import Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent.models import Gate, PipelineRun, VectorCandidate

PIPELINE = "vectorise.review"
Decision = Literal["approve", "reject"]
GateState = Literal["open", "resolved", "expired", "superseded", "cancelled"]


class GateReply(ApiModel):
    decision: Decision
    bound_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class GateRecord(ApiModel):
    id: int
    gate_ref: str  # the id of this gate in the one gate resource (`gate_api`, `/api/gates/{gate_ref}`)
    kind: Literal["edge_approval"] = "edge_approval"
    pipeline_run_id: int
    run_id: int | None
    candidate_id: int
    bound_digest: str
    state: GateState
    decision: Decision | None
    replied_by: str | None
    resolved: dt.datetime | None
    expires: dt.datetime


def _utc(value: dt.datetime) -> dt.datetime:
    return value.replace(tzinfo=dt.UTC) if value.tzinfo is None else value.astimezone(dt.UTC)


def _record(gate: Gate) -> GateRecord:
    return GateRecord(
        id=gate.id,
        gate_ref=f"gate_e{gate.id:010d}",
        pipeline_run_id=gate.pipeline_run_id,
        run_id=gate.run_id,
        candidate_id=gate.candidate_id,
        bound_digest=gate.bound_digest,
        state=cast(GateState, gate.state),
        decision=cast(Decision | None, gate.decision),
        replied_by=gate.replied_by,
        resolved=_utc(gate.resolved) if gate.resolved is not None else None,
        expires=_utc(gate.expires),
    )


def record_of(gate: Gate) -> GateRecord:
    return _record(gate)


def start_review(s: Session, item_id: int) -> PipelineRun:
    """Stage zero produces the candidate. The engine commits the pipeline and run together."""
    now = dt.datetime.now(dt.UTC)
    pipeline = PipelineRun(
        pipeline_name=PIPELINE,
        status="running",
        current_stage=0,
        input_json=json.dumps({"item_id": item_id}),
        state_json="{}",
        output_json=None,
        created=now,
        updated=now,
    )
    s.add(pipeline)
    s.flush()
    return pipeline


def open_review(s: Session, pipeline: PipelineRun, run_id: int, candidate: VectorCandidate) -> None:
    now = dt.datetime.now(dt.UTC)
    s.add(
        Gate(
            pipeline_run_id=pipeline.id,
            run_id=run_id,
            item_id=candidate.item_id,
            candidate_id=candidate.id,
            bound_digest=candidate.svg_sha256,
            expires=now + dt.timedelta(days=7),
            opened=now,
        )
    )
    pipeline.state_json = json.dumps({"candidate_id": candidate.id, "svg_sha256": candidate.svg_sha256})
    pipeline.status = "waiting"
    pipeline.updated = now


def mark_blocked(pipeline: PipelineRun, reason: str) -> None:
    pipeline.status = "blocked"
    pipeline.output_json = json.dumps({"reason": reason})
    pipeline.updated = dt.datetime.now(dt.UTC)


def block(s: Session, pipeline: PipelineRun, reason: str) -> None:
    mark_blocked(pipeline, reason)
    s.commit()


def _finish_edges(s: Session, pipeline_ids: list[int], reason: str) -> None:
    for pipeline_id in pipeline_ids:
        mark_blocked(s.get_one(PipelineRun, pipeline_id), reason)


def supersede(s: Session, candidate_ids: list[int]) -> None:
    if not candidate_ids:
        return
    now = dt.datetime.now(dt.UTC)
    changed = list(
        s.scalars(
            update(Gate)
            .where(Gate.candidate_id.in_(candidate_ids), Gate.state == "open")
            .values(state="superseded", resolved=now)
            .returning(Gate.pipeline_run_id)
        )
    )
    _finish_edges(s, changed, "candidate_superseded")


def expire(s: Session, item_id: int | None = None) -> None:
    now = dt.datetime.now(dt.UTC)
    expired = select(Gate.id).where(Gate.state == "open", Gate.expires <= now)
    if item_id is not None:
        expired = expired.where(Gate.item_id == item_id)
    ids = list(s.scalars(expired))
    if not ids:
        return
    changed = list(
        s.scalars(
            update(Gate)
            .where(Gate.id.in_(ids), Gate.state == "open")
            .values(state="expired", resolved=now)
            .returning(Gate.pipeline_run_id)
        )
    )
    _finish_edges(s, changed, "approval_expired")
    s.commit()


def cancel(s: Session, gate_id: int) -> GateRecord:
    """Close an open edge approval on a principal's say-so; the pipeline it held is blocked (`approval_cancelled`)."""
    now = dt.datetime.now(dt.UTC)
    pipeline_id = s.scalars(
        update(Gate)
        .where(Gate.id == gate_id, Gate.state == "open", Gate.expires > now)
        .values(state="cancelled", resolved=now, replied_by="owner")
        .returning(Gate.pipeline_run_id)
        .execution_options(synchronize_session=False)
    ).first()
    gate = s.get(Gate, gate_id, populate_existing=True)
    if gate is None:
        raise KeyError(f"There is no gate {gate_id}.")
    if pipeline_id is None:
        s.rollback()
        gate = s.get_one(Gate, gate_id, populate_existing=True)
        expire(s, gate.item_id)  # past its time and not yet swept: it expired, it was not cancelled
        gate = s.get_one(Gate, gate_id, populate_existing=True)
        if gate.state == "cancelled":
            return _record(gate)
        raise ValueError(f"This approval is already {gate.state}, so it cannot be cancelled.")
    _finish_edges(s, [pipeline_id], "approval_cancelled")
    s.commit()
    return _record(gate)


def list_for_item(s: Session, item_id: int) -> list[GateRecord]:
    expire(s, item_id)
    return [_record(gate) for gate in s.scalars(select(Gate).where(Gate.item_id == item_id).order_by(Gate.id.desc()))]


def reply(s: Session, gate_id: int, body: GateReply) -> GateRecord:
    now = dt.datetime.now(dt.UTC)
    # The conditional update is the claim. Approval and the stage advance commit together.
    pipeline_id = s.scalars(
        update(Gate)
        .where(Gate.id == gate_id, Gate.state == "open", Gate.bound_digest == body.bound_digest, Gate.expires > now)
        .values(state="resolved", decision=body.decision, replied_by="owner", resolved=now)
        .returning(Gate.pipeline_run_id)
        .execution_options(synchronize_session=False)
    ).first()
    if pipeline_id is None:
        gate = s.get(Gate, gate_id, populate_existing=True)
        if gate is None:
            raise KeyError(f"There is no gate {gate_id}.")
        if gate.state == "resolved" and gate.bound_digest == body.bound_digest and gate.decision == body.decision:
            return _record(gate)
        expire(s, gate.item_id)
        raise ValueError("This approval is no longer open for that SVG.")
    pipeline = s.get_one(PipelineRun, pipeline_id)
    gate = s.get_one(Gate, gate_id, populate_existing=True)
    if body.decision == "approve":
        # Stage one publishes the approved artifact reference as the pipeline output.
        pipeline.current_stage = 2
        pipeline.status = "done"
        pipeline.output_json = pipeline.state_json
        pipeline.updated = now
    else:
        mark_blocked(pipeline, "approval_rejected")
    s.commit()
    return _record(gate)
