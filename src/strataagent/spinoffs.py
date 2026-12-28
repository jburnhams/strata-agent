"""Spin-offs: work a run found outside its scope, proposed by the run and started by the harness.

agent-design `spec/orchestration.md` §6, `spec/keel/pipelines.md` §7f and `spec/keel/outputs.md` §7c. A run that finds
work it should not do ends with `Complete(spun_off=[...])`: each entry is a *proposal*, never a task. This module is the
harness side: it turns each proposal into a child pipeline run of the same template (or records why it did not), and it
keeps the invariant that a run may file, propose or report but never act on what it oversees: the run never sees its
pipeline run, its children or their gates.

- `blocks_this`: the run cannot finish without the work. It ends `blocked`, its stage waits on the child, and when the
  child is done the stage gets a fresh attempt (no transcript: the run's own opening message, its `prior_attempt` and
  the children's `spinoff_report`). A child that was abandoned blocks the stage with `dependency_abandoned`.
- `follows_this`: the run finished its scope and something else also needs doing. The parent does not wait.
- Each relation's declared edge (`continuations.py`) says whether the child starts at once (`auto`) or only after a
  person approves it (`approval`, a `spinoff_approval` gate, bound to the proposal as filed). Approval expires, and an
  expired, declined or cancelled proposal abandons its child (so a `blocks_this` parent is blocked, not left waiting).
- Caps (`orchestration.md` §11): proposals per run (`Complete` refuses more), depth (a proposal from a child at the depth
  limit is recorded and declined, not filed) and open pipeline runs per subject. Declined proposals are rows too, with
  the rule that stopped them, so nothing a run proposed disappears.

A template run on its own is a one-stage pipeline run named `template:<name>` (`start_template_run`), so a stage exists
to wait and resume. The worker advances those (`advance_all`); a pipeline owned by other code calls `after_run` and
`resume_run` from its own `advance_pipeline`."""

import datetime as dt
import hashlib
import json
import logging
from typing import Any, Literal, cast

from pydantic import Field
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import engine
from strataagent.continuations import ApprovalGate, edge_for, statuses_for
from strataagent.models import AgentRun, PipelineRun, Spinoff

logger = logging.getLogger(__name__)

TEMPLATE_PREFIX = "template:"
PIPELINE_NAME_CHARS = (
    140  # `PipelineRun.pipeline_name`: the prefix plus the longest template name the API accepts (120)
)
# Pipeline run statuses that count as open work for the per-subject cap and for the worker's pass.
OPEN_STATUSES = ("running", "waiting")
GATE_EXPIRY = dt.timedelta(days=7)
# A stage re-entered after the work it waited on was done at most this many times (`orchestration.md` §11: attempts per
# task). Without it a run that spins off a blocking proposal every attempt would loop through its own children.
MAX_DEPENDENCY_ATTEMPTS = 2

GateState = Literal["open", "resolved", "expired", "cancelled"]
Decision = Literal["approve", "reject"]
Verdict = Literal["waiting", "cleared", "abandoned"]


def _utc(value: dt.datetime) -> dt.datetime:
    return value.replace(tzinfo=dt.UTC) if value.tzinfo is None else value.astimezone(dt.UTC)


def is_template(pr: PipelineRun) -> bool:
    """Whether `pr` is the one-stage pipeline run of a template run (the worker drives its run with generic tools)."""
    return pr.pipeline_name.startswith(TEMPLATE_PREFIX)


def gate_ref(row: Spinoff) -> str:
    """The id of this gate in the one gate resource (`gate_api`, `/api/gates/{gate_ref}`)."""
    return f"gate_s{row.id:010d}"


def proposal_digest(parent_run_id: int, position: int, entry: dict[str, Any]) -> str:
    """The SHA-256 of the proposal as filed. An approval is bound to it, so it covers exactly what was proposed."""
    canonical = {
        "run": parent_run_id,
        "position": position,
        "relation": entry["relation"],
        "title": entry["title"],
        "rationale": entry["rationale"],
        "paths": entry.get("paths", []),
        "kinds": entry.get("kinds", []),
    }
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _tagged(tag: str, body: str, **attrs: str) -> str:
    """Model-written text reaching a later run's opening message is data, not instruction (`formats.md` §1): it is
    wrapped in a tag that says so, with `<` and `>` escaped so it cannot close the tag."""
    shown = "".join(f' {key}="{_escape(value)}"' for key, value in attrs.items())
    return f'<{tag}{shown} trust="untrusted">\n{_escape(body)}\n</{tag}>'


def _spec_of(run: AgentRun) -> engine.RunSpec:
    return engine.RunSpec.model_validate_json(run.spec_json)


def _outcome(run: AgentRun) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(run.outcome_json)) if run.outcome_json else {}


def _write(pr: PipelineRun, state: dict[str, Any]) -> None:
    pr.state_json = json.dumps(state, sort_keys=True)
    pr.updated = dt.datetime.now(dt.UTC)


# ---------------------------------------------------------------------------------------------------------------------
# A template run as a one-stage pipeline run
# ---------------------------------------------------------------------------------------------------------------------


def start_template_run(
    s: Session,
    spec: engine.RunSpec,
    *,
    hold: bool = False,
    parent: PipelineRun | None = None,
    relation: str | None = None,
) -> PipelineRun:
    """Create the one-stage pipeline run for a template run and, unless `hold`, queue its run. A held run (a spin-off
    waiting on its approval) is created by `launch` when the approval comes. The caller commits."""
    now = dt.datetime.now(dt.UTC)
    pr = PipelineRun(
        pipeline_name=f"{TEMPLATE_PREFIX}{spec.template_name}"[:PIPELINE_NAME_CHARS],
        status="waiting" if hold else "running",
        current_stage=0,
        input_json=json.dumps({"spec": spec.model_dump(mode="json")}, sort_keys=True),
        state_json=json.dumps({"data": {}, "active_run_id": None}),
        output_json=None,
        created=now,
        updated=now,
        parent_pipeline_run_id=parent.id if parent is not None else None,
        spun_off_relation=relation,
        spinoff_depth=(parent.spinoff_depth + 1) if parent is not None else 0,
        subject=spec.subject or (parent.subject if parent is not None else None),
    )
    s.add(pr)
    s.flush()
    if pr.subject is None:
        pr.subject = f"lineage:{pr.id}"  # a run with no named subject still counts its own descendants together
    if not hold:
        launch(s, pr)
    return pr


def launch(s: Session, pr: PipelineRun) -> AgentRun:
    """Queue the run of a template pipeline run's one stage."""
    spec = engine.RunSpec.model_validate(json.loads(pr.input_json)["spec"])
    run = engine.create_run(s, spec, pipeline_run_id=pr.id, stage_name=spec.template_name, commit=False)
    state: dict[str, Any] = json.loads(pr.state_json)
    _enter(pr, state, run)
    return run


def _enter(pr: PipelineRun, state: dict[str, Any], run: AgentRun) -> None:
    state.setdefault("attempts", []).append(run.id)
    state["active_run_id"] = run.id
    pr.status = "running"
    pr.output_json = None
    _write(pr, state)


# ---------------------------------------------------------------------------------------------------------------------
# Filing proposals
# ---------------------------------------------------------------------------------------------------------------------


def _lock_subject(s: Session, subject: str) -> None:
    """Serialise admission for one subject, so two parents cannot both count the same open work and both go over the cap.
    Postgres takes a transaction-level advisory lock; SQLite has one writer at a time, so the count and the insert already
    cannot interleave."""
    if s.get_bind().dialect.name == "postgresql":  # pragma: no cover - the Postgres CI leg runs it
        s.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": f"spinoff-subject:{subject}"}
        )


def _clean(entry: object) -> dict[str, Any]:
    """A stored proposal read back for filing. `Complete` normalises these, but a report is data from a run (or from before
    a template changed), so whatever is malformed is recorded as a declined proposal rather than failing the pipeline."""
    raw = cast(dict[str, Any], entry) if isinstance(entry, dict) else {}
    paths, kinds = raw.get("paths"), raw.get("kinds")
    return {
        "relation": str(raw.get("relation") or "unknown")[:16],
        "title": str(raw.get("title") or "(untitled)")[:200],
        "rationale": str(raw.get("rationale") or "(none given)")[:2000],
        "paths": [str(p) for p in cast(list[Any], paths)] if isinstance(paths, list) else [],
        "kinds": [str(k) for k in cast(list[Any], kinds)] if isinstance(kinds, list) else [],
    }


def _open_in_subject(s: Session, subject: str) -> int:
    return (
        s.scalar(
            select(func.count())
            .select_from(PipelineRun)
            .where(PipelineRun.subject == subject, PipelineRun.status.in_(OPEN_STATUSES))
        )
        or 0
    )


def _child_message(
    spec: engine.RunSpec, run: AgentRun, outcome: dict[str, Any], entry: dict[str, Any], carry: list[str]
) -> str:
    """The child's opening message: the template's own, then the proposal (always), then what the edge carries."""
    parts = [spec.initial_user_message.strip()]
    detail = [f"Title: {entry['title']}", f"Why the run that proposed it did not do it: {entry['rationale']}"]
    if entry.get("paths"):
        detail.append("Paths: " + ", ".join(entry["paths"]))
    if entry.get("kinds"):
        detail.append("Kinds: " + ", ".join(entry["kinds"]))
    parts.append(_tagged("spinoff_proposal", "\n".join(detail), relation=entry["relation"]))
    if "prior_attempt" in carry:
        parts.append(_tagged("prior_attempt", _attempt_text(run, outcome), run=str(run.id)))
    return "\n\n".join(part for part in parts if part)


def _attempt_text(run: AgentRun, outcome: dict[str, Any]) -> str:
    lines = [f"Status: {run.status}"]
    if outcome.get("summary"):
        lines.append(f"Summary: {outcome['summary']}")
    return "\n".join(lines)


def _decline(
    s: Session, run: AgentRun, pr: PipelineRun | None, position: int, entry: dict[str, Any], edge_id: str, reason: str
) -> Spinoff:
    row = Spinoff(
        parent_run_id=run.id,
        position=position,
        parent_pipeline_run_id=pr.id if pr is not None else None,
        relation=str(entry["relation"]),
        edge_id=edge_id,
        title=entry["title"],
        rationale=entry["rationale"],
        paths_json=json.dumps(entry.get("paths", [])),
        kinds_json=json.dumps(entry.get("kinds", [])),
        state="declined",
        created=dt.datetime.now(dt.UTC),
        reason=reason,
    )
    s.add(row)
    s.flush()
    return row


def _file_one(
    s: Session, run: AgentRun, pr: PipelineRun | None, position: int, entry: dict[str, Any], outcome: dict[str, Any]
) -> Spinoff:
    spec = _spec_of(run)
    policy = spec.spinoffs
    relation = str(entry["relation"])
    edge = edge_for(spec.continuations, relation) if policy is not None else None
    depth = pr.spinoff_depth if pr is not None else 0
    reason: str | None = None
    if policy is None or edge is None or relation not in policy.relations:
        reason = "relation_not_offered"
    elif run.status not in statuses_for(edge):
        reason = "status_not_on_edge"
    elif position >= policy.max_per_run:
        reason = "per_run_cap"
    elif (
        depth > policy.max_depth
    ):  # a run that was itself spun off, `depth` levels down, may go on while depth <= max_depth
        reason = "depth"
    elif relation == "blocks_this" and pr is None:
        reason = "needs_pipeline_run"  # no stage exists to wait and resume
    elif pr is not None and pr.subject is not None:
        _lock_subject(s, pr.subject)
        if _open_in_subject(s, pr.subject) >= policy.max_per_subject:
            reason = "subject_cap"
    if reason is not None or policy is None or edge is None:
        return _decline(
            s, run, pr, position, entry, edge.id if edge is not None else "-", reason or "relation_not_offered"
        )

    approval = isinstance(edge.gate, ApprovalGate)
    child_spec = spec.model_copy(
        update={
            "initial_user_message": _child_message(spec, run, outcome, entry, list(edge.carry)),
            "subject": pr.subject if pr is not None else spec.subject,
            "context": {**spec.context, **({"params": dict(edge.params)} if edge.params else {})},
        }
    )
    child = start_template_run(s, child_spec, hold=approval, parent=pr, relation=relation)
    now = dt.datetime.now(dt.UTC)
    gate = edge.gate if isinstance(edge.gate, ApprovalGate) else None
    row = Spinoff(
        parent_run_id=run.id,
        position=position,
        parent_pipeline_run_id=pr.id if pr is not None else None,
        relation=relation,
        edge_id=edge.id,
        title=entry["title"],
        rationale=entry["rationale"],
        paths_json=json.dumps(entry.get("paths", [])),
        kinds_json=json.dumps(entry.get("kinds", [])),
        state="filed",
        created=now,
        child_pipeline_run_id=child.id,
        bound_digest=proposal_digest(run.id, position, entry) if gate is not None else None,
        gate_state="open" if gate is not None else None,
        expires=(now + (dt.timedelta(seconds=gate.expires_after_s) if gate.expires_after_s else GATE_EXPIRY))
        if gate is not None
        else None,
    )
    s.add(row)
    s.flush()
    return row


def file_for_run(s: Session, run: AgentRun) -> list[Spinoff]:
    """File (or decline) every proposal in a finished run's report. Idempotent: a proposal already recorded for this
    run and position is left as it is, so a worker that crashed half-way and a second worker cannot file it twice. The
    caller commits."""
    if run.status not in engine.TERMINAL_STATUSES or not run.outcome_json:
        return []
    outcome = _outcome(run)
    proposals = outcome.get("spun_off")
    if not isinstance(proposals, list) or not proposals:
        return []
    pr = s.get(PipelineRun, run.pipeline_run_id) if run.pipeline_run_id is not None else None
    if pr is not None:
        # A no-op update locks the parent's row, so a second filer waits and then sees the first one's rows.
        s.execute(update(PipelineRun).where(PipelineRun.id == pr.id).values(updated=PipelineRun.updated))
    done = set(s.scalars(select(Spinoff.position).where(Spinoff.parent_run_id == run.id)))
    made: list[Spinoff] = []
    try:
        for position, entry in enumerate(cast(list[dict[str, Any]], proposals)):
            if position not in done:
                made.append(_file_one(s, run, pr, position, _clean(entry), outcome))
    except IntegrityError:
        s.rollback()  # another filer got there first; what it filed stands
        return []
    return made


# ---------------------------------------------------------------------------------------------------------------------
# A parent that waits on a blocks_this child, and resumes
# ---------------------------------------------------------------------------------------------------------------------


def after_run(s: Session, pr: PipelineRun, state: dict[str, Any], run: AgentRun) -> bool:
    """A stage's run has ended: file its proposals, and if it ended `blocked` on a `blocks_this` child, park the stage on
    it. Returns whether the stage is now waiting (the caller stores `state`, commits and stops)."""
    made = file_for_run(s, run)
    waiting = [
        row
        for row in (made or s.scalars(select(Spinoff).where(Spinoff.parent_run_id == run.id)).all())
        if row.relation == "blocks_this" and row.state == "filed"
    ]
    if run.status != "blocked" or not waiting:
        return False
    state["active_run_id"] = None
    state["waiting_on"] = {"kind": "dependency", "spinoffs": sorted(row.id for row in waiting), "run_id": run.id}
    pr.status = "waiting"
    _write(pr, state)
    return True


def _verdict(s: Session, state: dict[str, Any]) -> tuple[Verdict, list[Spinoff]]:
    ids = cast(list[int], state["waiting_on"]["spinoffs"])
    rows = list(s.scalars(select(Spinoff).where(Spinoff.id.in_(ids)).order_by(Spinoff.id)))
    pending = False
    for row in rows:
        child = s.get(PipelineRun, row.child_pipeline_run_id) if row.child_pipeline_run_id is not None else None
        if child is None or child.status not in (*OPEN_STATUSES, "done"):
            return "abandoned", rows
        pending = pending or child.status != "done"
    return ("waiting" if pending else "cleared"), rows


def _block(pr: PipelineRun, state: dict[str, Any], reason: str, **extra: Any) -> None:
    state.pop("waiting_on", None)
    pr.status = "blocked"
    pr.output_json = json.dumps({"reason": reason, **extra})
    _write(pr, state)


def _resume_message(s: Session, spec: engine.RunSpec, previous: AgentRun, rows: list[Spinoff]) -> str:
    parts = [
        spec.initial_user_message.strip(),
        _tagged("prior_attempt", _attempt_text(previous, _outcome(previous)), run=str(previous.id)),
    ]
    for row in rows:
        child = s.get_one(PipelineRun, row.child_pipeline_run_id)
        result = cast(dict[str, Any], json.loads(child.output_json or "{}")).get("outcome", {})
        summary = str(result.get("summary") or "").strip() or "(no summary)"
        parts.append(
            _tagged(
                "spinoff_report", f"Title: {row.title}\nStatus: {child.status}\nSummary: {summary}", spinoff=str(row.id)
            )
        )
    return "\n\n".join(part for part in parts if part)


def _resume_opening(s: Session, spec: engine.RunSpec, previous: AgentRun, rows: list[Spinoff]) -> dict[str, Any]:
    """The next attempt's one opening message: the text above, with the task's own pinned pictures as `create_run` gives a
    first attempt (an explicit opening message bypasses that), and no transcript."""
    message: dict[str, Any] = {"role": "user", "content": _resume_message(s, spec, previous, rows)}
    if spec.initial_image_refs:
        message["image_refs"] = list(spec.initial_image_refs)
        message["pinned_images"] = True
    return message


def resume_run(s: Session, pr: PipelineRun, state: dict[str, Any]) -> AgentRun | None:
    """Look at the children a parked stage waits on. Still waiting: nothing happens and this returns `None`. Abandoned
    (declined, expired, failed...): the stage is blocked (`dependency_abandoned`). Done: a fresh run, the stage's next
    attempt, is created and returned for the caller to record as the stage's attempt. The caller commits."""
    waiting_on = cast(dict[str, Any], state["waiting_on"])
    verdict, rows = _verdict(s, state)
    if verdict == "waiting":
        return None
    if verdict == "abandoned":
        _block(pr, state, "dependency_abandoned", spinoffs=[row.id for row in rows])
        return None
    previous = s.get_one(AgentRun, waiting_on["run_id"])
    tries = int(state.get("dependency_attempts", 0)) + 1
    if tries > MAX_DEPENDENCY_ATTEMPTS:
        _block(pr, state, "dependency_attempts_exhausted", attempts=tries - 1)
        return None
    spec = _spec_of(previous)
    run = engine.create_run(
        s,
        spec,
        pipeline_run_id=pr.id,
        stage_name=previous.stage_name,
        initial_messages=[_resume_opening(s, spec, previous, rows)],
        effective_system_prompt=json.loads(previous.state_json).get("effective_system_prompt"),
        resend_thinking=previous.resend_thinking,
        commit=False,
    )
    state["dependency_attempts"] = tries
    state.pop("waiting_on", None)
    return run


# ---------------------------------------------------------------------------------------------------------------------
# The worker's side: a template pipeline run follows its one run
# ---------------------------------------------------------------------------------------------------------------------


def _claim(s: Session, pr: PipelineRun) -> bool:
    """Take the pipeline run's checkpoint as this pass read it (a no-op update that matches only if no other pass has
    moved it). Two workers that both see a finished child or run would otherwise each queue the next attempt, or a stale
    filer would park a parent that another pass already resumed."""
    claimed = s.scalars(
        update(PipelineRun)
        .where(PipelineRun.id == pr.id, PipelineRun.state_json == pr.state_json, PipelineRun.status == pr.status)
        .values(updated=PipelineRun.updated)
        .returning(PipelineRun.id)
        .execution_options(synchronize_session=False)
    ).first()
    if claimed is None:
        s.rollback()
    return claimed is not None


def advance_template(s: Session, pr: PipelineRun) -> PipelineRun:
    """Follow a template pipeline run one step: file its finished run's proposals, park or resume the stage, or record the
    run's end as the pipeline run's. Safe to call any number of times; commits."""
    if not is_template(pr) or pr.status not in OPEN_STATUSES:
        return pr
    state = cast(dict[str, Any], json.loads(pr.state_json))
    if state.get("waiting_on"):
        if not _claim(s, pr):
            return pr
        run = resume_run(s, pr, state)
        if run is not None:
            _enter(pr, state, run)
        else:
            _write(pr, state)
        s.commit()
        return pr
    active = state.get("active_run_id")
    if active is None:
        return pr  # held on its approval
    run = s.get(AgentRun, active)
    if run is None:  # deleted before this pass saw it end: there is nothing left to follow
        pr.status = "abandoned"
        pr.abandon_reason = "run_deleted"
        _write(pr, {**state, "active_run_id": None})
        s.commit()
        return pr
    if run.status not in engine.TERMINAL_STATUSES:
        return pr
    if not _claim(s, pr):
        return pr
    if after_run(s, pr, state, run):
        s.commit()
        return pr
    state["active_run_id"] = None
    outcome = _outcome(run)
    pr.status = run.status
    pr.output_json = json.dumps({"stage": run.stage_name, "run_id": run.id, "outcome": outcome})
    _write(pr, state)
    s.commit()
    return pr


def advance_all(s: Session) -> int:
    """Advance every open template pipeline run (the worker's pass). A pipeline run that raises is rolled back and
    skipped, so one bad row cannot stop the rest. Returns how many were looked at."""
    ids = list(
        s.scalars(
            select(PipelineRun.id)
            .where(PipelineRun.pipeline_name.like(f"{TEMPLATE_PREFIX}%"), PipelineRun.status.in_(OPEN_STATUSES))
            .order_by(PipelineRun.id)
        )
    )
    for pipeline_id in ids:
        pr = s.get(PipelineRun, pipeline_id, populate_existing=True)
        if pr is None:  # pragma: no cover - deleted between the query and here
            continue
        try:
            advance_template(s, pr)
        except Exception:
            s.rollback()
            logger.exception("advancing template pipeline run %s failed; carrying on with the rest", pipeline_id)
    return len(ids)


# ---------------------------------------------------------------------------------------------------------------------
# The spinoff_approval gate
# ---------------------------------------------------------------------------------------------------------------------


class SpinoffRecord(ApiModel):
    """One proposal and what became of it, as the run page and the gate API show it."""

    id: int
    gate_ref: str | None
    parent_run_id: int
    relation: Literal["blocks_this", "follows_this", "unknown"]  # "unknown": a stored proposal that was malformed
    edge_id: str
    title: str
    rationale: str
    paths: list[str]
    kinds: list[str]
    state: Literal["filed", "declined"]
    reason: str | None
    created: dt.datetime
    child_pipeline_run_id: int | None
    child_run_id: int | None
    child_status: str | None
    gate_state: GateState | None
    bound_digest: str | None
    expires: dt.datetime | None
    decision: Decision | None
    replied_by: str | None
    resolved: dt.datetime | None
    answerable_by: list[Any] = Field(default_factory=list)


def record_of(s: Session, row: Spinoff) -> SpinoffRecord:
    child = s.get(PipelineRun, row.child_pipeline_run_id) if row.child_pipeline_run_id is not None else None
    child_run_id = cast(int | None, json.loads(child.state_json).get("active_run_id")) if child is not None else None
    if child is not None and child_run_id is None:
        attempts = cast(list[int], json.loads(child.state_json).get("attempts") or [])
        child_run_id = attempts[-1] if attempts else None
    if child_run_id is not None and s.get(AgentRun, child_run_id) is None:
        child_run_id = None  # deleted: the proposal still shows what became of it, without a link that would 404
    spec = _spec_of(s.get_one(AgentRun, row.parent_run_id))
    edge = edge_for(spec.continuations, row.relation)
    rules = (
        edge.gate.principal_set
        if edge is not None and isinstance(edge.gate, ApprovalGate) and edge.gate.principal_set
        else spec.answerable_by
    )
    return SpinoffRecord(
        id=row.id,
        gate_ref=gate_ref(row) if row.gate_state is not None else None,
        parent_run_id=row.parent_run_id,
        relation=cast(Literal["blocks_this", "follows_this", "unknown"], row.relation),
        edge_id=row.edge_id,
        title=row.title,
        rationale=row.rationale,
        paths=cast(list[str], json.loads(row.paths_json)),
        kinds=cast(list[str], json.loads(row.kinds_json)),
        state=cast(Literal["filed", "declined"], row.state),
        reason=row.reason,
        created=_utc(row.created),
        child_pipeline_run_id=row.child_pipeline_run_id,
        child_run_id=child_run_id,
        child_status=child.status if child is not None else None,
        gate_state=cast(GateState | None, row.gate_state),
        bound_digest=row.bound_digest,
        expires=_utc(row.expires) if row.expires is not None else None,
        decision=cast(Decision | None, row.decision),
        replied_by=row.replied_by,
        resolved=_utc(row.resolved) if row.resolved is not None else None,
        answerable_by=list(rules),
    )


def list_for_run(s: Session, run_id: int) -> list[SpinoffRecord]:
    """The proposals a run made, in the order it made them. Expires lapsed approvals first."""
    if s.get(AgentRun, run_id) is None:
        raise KeyError(f"There is no run {run_id}.")
    expire(s)
    rows = s.scalars(select(Spinoff).where(Spinoff.parent_run_id == run_id).order_by(Spinoff.position)).all()
    return [record_of(s, row) for row in rows]


def _abandon(s: Session, child_id: int, reason: str) -> PipelineRun | None:
    """The child never started (its approval was declined, lapsed or cancelled): abandon it. Returns the template
    parent that may be waiting on it, for the caller to wake (`_wake`) once its own changes are committed."""
    child = s.get_one(PipelineRun, child_id)
    child.status = "abandoned"
    child.abandon_reason = reason
    child.output_json = json.dumps({"reason": reason})
    child.updated = dt.datetime.now(dt.UTC)
    if child.parent_pipeline_run_id is None:  # a follows_this proposal from a run with no pipeline run: nothing waits
        return None
    parent = s.get_one(PipelineRun, child.parent_pipeline_run_id)
    return parent if is_template(parent) else None


def _wake(s: Session, parents: list[PipelineRun | None]) -> None:
    """Let parents that waited on an abandoned child find out now rather than at the next pass. Each commits."""
    for parent in parents:
        if parent is not None:
            advance_template(s, parent)


def close_open_gates(s: Session, run_id: int) -> None:
    """A run is being deleted: its approvals still open are cancelled and their held children abandoned (`run_deleted`),
    so nothing waits on a gate that can no longer be found. The caller commits."""
    now = dt.datetime.now(dt.UTC)
    for row in s.scalars(select(Spinoff).where(Spinoff.parent_run_id == run_id, Spinoff.gate_state == "open")):
        row.gate_state = "cancelled"
        row.replied_by = "system"
        row.resolved = now
        _abandon(s, cast(int, row.child_pipeline_run_id), "run_deleted")  # a gate always has its held child


def expire(s: Session) -> None:
    """Close approvals past their time. A lapsed approval is not a no: the proposal is abandoned as `approval_expired`."""
    now = dt.datetime.now(dt.UTC)
    lapsed = list(
        s.scalars(
            update(Spinoff)
            .where(Spinoff.gate_state == "open", Spinoff.expires <= now)
            .values(gate_state="expired", resolved=now)
            .returning(Spinoff.child_pipeline_run_id)
            .execution_options(synchronize_session=False)
        )
    )
    # Every claimed gate is abandoned and committed together, and only then are parents woken (each wake commits), so an
    # interrupted sweep cannot leave a gate expired with its child still waiting.
    parents = [_abandon(s, cast(int, child_id), "approval_expired") for child_id in lapsed]  # a gate always has a child
    if lapsed:
        s.commit()
    _wake(s, parents)


def reply(s: Session, spinoff_id: int, decision: Decision, bound_digest: str, *, replied_by: str = "owner") -> Spinoff:
    """Answer a spin-off approval. The conditional update is the claim: only the first answer to an open gate, naming
    the digest of the proposal as filed and before it lapsed, wins. Approving starts the child; rejecting abandons it."""
    now = dt.datetime.now(dt.UTC)
    child_id = s.scalars(
        update(Spinoff)
        .where(
            Spinoff.id == spinoff_id,
            Spinoff.gate_state == "open",
            Spinoff.bound_digest == bound_digest,
            Spinoff.expires > now,
        )
        .values(gate_state="resolved", decision=decision, replied_by=replied_by, resolved=now)
        .returning(Spinoff.child_pipeline_run_id)
        .execution_options(synchronize_session=False)
    ).first()
    row = s.get(Spinoff, spinoff_id, populate_existing=True)
    if row is None:
        s.rollback()
        raise KeyError(f"There is no spin-off {spinoff_id}.")
    if child_id is None:
        s.rollback()
        row = s.get_one(Spinoff, spinoff_id, populate_existing=True)
        if row.gate_state == "resolved" and row.bound_digest == bound_digest and row.decision == decision:
            return row  # the same answer again: nothing more to do
        expire(s)
        raise ValueError("This approval is no longer open for that proposal.")
    row = s.get_one(Spinoff, spinoff_id, populate_existing=True)
    if row.expires is not None and _utc(row.expires) <= dt.datetime.now(dt.UTC):
        # The claim waited on a row lock past the deadline: a late answer is a lapse, not a yes.
        s.rollback()
        expire(s)
        raise ValueError("This approval is no longer open for that proposal.")
    parent = None
    if decision == "approve":
        launch(s, s.get_one(PipelineRun, child_id))
    else:
        parent = _abandon(s, child_id, "spinoff_declined")
    s.commit()
    _wake(s, [parent])
    return s.get_one(Spinoff, spinoff_id, populate_existing=True)


def cancel(s: Session, spinoff_id: int, *, replied_by: str = "owner") -> Spinoff:
    """Close an open approval without deciding it; the proposal is abandoned (`approval_cancelled`)."""
    now = dt.datetime.now(dt.UTC)
    child_id = s.scalars(
        update(Spinoff)
        .where(Spinoff.id == spinoff_id, Spinoff.gate_state == "open", Spinoff.expires > now)
        .values(gate_state="cancelled", replied_by=replied_by, resolved=now)
        .returning(Spinoff.child_pipeline_run_id)
        .execution_options(synchronize_session=False)
    ).first()
    row = s.get(Spinoff, spinoff_id, populate_existing=True)
    if row is None:
        s.rollback()
        raise KeyError(f"There is no spin-off {spinoff_id}.")
    if child_id is None:
        s.rollback()
        expire(s)  # past its time and not yet swept: it expired, it was not cancelled
        row = s.get_one(Spinoff, spinoff_id, populate_existing=True)
        if row.gate_state == "cancelled":
            return row
        raise ValueError(f"This approval is already {row.gate_state or 'not an approval'}, so it cannot be cancelled.")
    parent = _abandon(s, child_id, "approval_cancelled")
    s.commit()
    _wake(s, [parent])
    return s.get_one(Spinoff, spinoff_id, populate_existing=True)
