"""Etch drawing requests over the ordinary authoring runs.

No worker hook and no second queue: `accept` starts a low-priority authoring run that a worker resumes like any other,
and every status is read from that run. A model served by an ACP agent group (`acp-haiku`; the contract takes no slashed agent ids) answers at once, so
its run is only queued here and the worker draws it. Free models only means an allow-list of exact model IDs or strata-models free groups from the app home's
`etch-service.json` and a run that cost anything is never consumed.
"""

import datetime
import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Any

from pydantic import Field, SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import clients, engine, settings
from strataagent.authoring import runner as authoring
from strataagent.authoring import verdicts
from strataagent.authoring.kind import Kind
from strataagent.authoring.verdicts import VerdictOut
from strataagent.diagrams import looks
from strataagent.etch.adapter import compile_brief
from strataagent.etch.contract import Candidate, ConsumeDrawing, DrawingStatus, DrawingVerdict, SubmitDrawing
from strataagent.models import AgentRun, AuthoringCandidate, AuthoringReading, AuthoringRun, EtchRequest

# One write, one retry and Complete, with room for a refused call.
ONE_REPLY_TURNS = 8
CHECKED_TURNS = 12  # a write, four edits and Complete, with room for refused calls
MAX_SVG_BYTES = 1024 * 1024
CONFIG_FILE = "etch-service.json"


class EtchSettings(ApiModel):
    enabled: bool = False
    auth_token: SecretStr | None = None
    allowed_models: list[str] = Field(
        default_factory=list
    )  # exact IDs of models known to be free; nothing else is accepted


def configuration() -> EtchSettings:
    """Opt-in settings; an enabled service without a token or a model allow-list is a startup error, never open."""
    path = Path(settings.SETTINGS.home()) / CONFIG_FILE
    config = EtchSettings.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else EtchSettings()
    if config.enabled and (config.auth_token is None or not config.auth_token.get_secret_value()):
        raise ValueError(f"Enable Etch only with a non-empty auth token in {CONFIG_FILE}.")
    if config.enabled and not config.allowed_models:
        raise ValueError(
            f"Enable Etch only with allowed_models (exact free model IDs or free groups such as `free`) in {CONFIG_FILE}."
        )
    return config


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _unjudged(author: str, kind: str, brief: dict[str, Any]) -> tuple[Kind, int] | None:
    """The kind and turn limit for a drawing by the strong author, who answers to code checks and to no judge; None for
    anyone else's. A child-vivid emoji with no labels is one reply; anything else may also edit."""
    if kind != "diagram_svg" or author != settings.etch_one_reply_author():
        return None
    from strataagent.authoring import library
    from strataagent.authoring.kinds import diagram_checked, diagram_solo

    try:
        look = looks.resolve(str(brief.get("look") or "")).name
    except ValueError:
        look = ""
    asked = library.asked(brief)
    if look == diagram_solo.LOOK and not brief.get("labels"):
        return (diagram_solo.LIBRARY_KIND, ONE_REPLY_TURNS + 4) if asked else (diagram_solo.KIND, ONE_REPLY_TURNS)
    return (diagram_checked.LIBRARY_KIND, CHECKED_TURNS + 4) if asked else (diagram_checked.KIND, CHECKED_TURNS)


def _start(s: Session, request: SubmitDrawing, config: EtchSettings) -> int:
    """Start the authoring run for this request; it parks at its first model call for a worker to resume."""
    allowed = set(config.allowed_models)
    for role, model in (("author", request.models.author), ("judge", request.models.judge)):
        if model not in allowed:
            raise ValueError(f"The {role} model {model!r} is not in the allowed models.")
    cap = request.budget.max_cost_usd or 0.001  # zero means free: a token cap on what must cost nothing
    kind, brief = compile_brief(
        request.definition,
        authoring_kind=request.authoring_kind,
        look=request.look.name if request.look else "",
    )
    max_turns = request.budget.max_turns
    if request.first_scene_svg:
        brief["_first_scene"] = request.first_scene_svg
    if unjudged := _unjudged(request.models.author, kind.name, brief):
        kind, max_turns = unjudged[0], min(max_turns, unjudged[1])
    budgets = engine.RunBudgets(max_turns=max_turns, max_cost_usd=cap, max_tokens_in=request.budget.max_tokens_in)
    models = {"author": request.models.author, "judge": request.models.judge}
    if any(
        clients.over_acp(model) for model in models.values()
    ):  # an agent answers at once: leave the run to the worker
        return authoring.queue_saved_authoring(
            s, kind, brief, models=models, budgets=budgets, template_name="authoring.etch"
        )
    result, _ = authoring.run_authoring(
        s,
        kind,
        brief,
        models=models,
        priority="low",
        allow_parked=True,
        max_turns=max_turns,
        max_cost_usd=cap,
        budgets=budgets,
        template_name="authoring.etch",
    )
    return result.authoring_run_id


def accept(s: Session, request: SubmitDrawing) -> DrawingStatus:
    config = configuration()
    body = request.model_dump(mode="json")
    digest = _digest(_canonical(body))
    existing = s.scalars(select(EtchRequest).where(EtchRequest.idempotency_key == request.idempotency_key)).first()
    if existing is not None:
        if existing.request_digest != digest:
            raise ValueError("This idempotency key was already used for a different drawing request.")
        return status(s, existing.uuid)
    run_id = _start(s, request, config)
    now = _now()
    row = EtchRequest(
        uuid=uuid.uuid4().hex,
        target=request.target,
        idempotency_key=request.idempotency_key,
        request_digest=digest,
        request_json=_canonical(body),
        authoring_kind=request.authoring_kind,
        created=now,
        updated=now,
        authoring_run_id=run_id,
    )
    s.add(row)
    try:
        s.commit()
    except IntegrityError:  # a concurrent identical request won the unique key; stop the run this one started
        s.rollback()
        saved = s.get(AuthoringRun, run_id)
        if saved is not None and saved.run_id:
            engine.fail_run(s, saved.run_id, "Duplicate Etch request.")
        winner = s.scalars(select(EtchRequest).where(EtchRequest.idempotency_key == request.idempotency_key)).first()
        if winner is None or winner.request_digest != digest:
            raise ValueError("This idempotency key was already used for a different drawing request.") from None
        return status(s, winner.uuid)
    return status(s, row.uuid)


def _row(s: Session, drawing_id: str) -> EtchRequest:
    row = s.scalars(select(EtchRequest).where(EtchRequest.uuid == drawing_id)).first()
    if row is None:
        raise KeyError(f"There is no drawing {drawing_id}.")
    return row


_GROUND = re.compile(r"<(?:\w+:)?rect\b[^>]*\bdata-bg=\"1\"[^>]*/>")


def _transparent(svg: str, look: str) -> str:
    """`svg` without its ground rect when the look it was drawn in is stored without one."""
    try:
        drop = looks.resolve(look).transparent
    except ValueError:
        return svg
    return _GROUND.sub("", svg, count=1) if drop else svg


def _best_attempt(s: Session, run: AuthoringRun) -> AuthoringCandidate | None:
    """What a finished run that passed nothing has to show: its latest version the judge kept, else its latest with
    nothing for code to fault, else its latest. A person reviews every picture, so a near miss is worth their look."""
    drawn = list(
        s.scalars(
            select(AuthoringCandidate)
            .where(AuthoringCandidate.authoring_run_id == run.id)
            .order_by(AuthoringCandidate.version.desc())
        )
    )
    kept = set(
        s.scalars(
            select(AuthoringReading.candidate_id).where(
                AuthoringReading.candidate_id.in_([c.id for c in drawn]), AuthoringReading.ok
            )
        )
    )
    return next(
        (c for c in drawn if c.id in kept), next((c for c in drawn if not c.code_problems), drawn[0] if drawn else None)
    )


def _candidate(s: Session, run: AuthoringRun, look: str = "") -> Candidate | None:
    cand = s.get(AuthoringCandidate, run.passed_candidate_id) if run.passed_candidate_id else _best_attempt(s, run)
    if cand is None:
        return None
    artifact = json.loads(cand.artifact_json)
    if run.kind == "diagram_shapes":  # its artifact is a shape list, not a document: draw it as the gate saw it
        from strataagent.authoring.kinds import diagram_shapes

        try:
            svg = diagram_shapes.svg_of(json.loads(run.brief_json), artifact)
        except ValueError:
            return None
    else:
        svg = str(artifact.get("svg") or "")
    svg = _transparent(svg, look)
    data = svg.encode()
    if not svg or len(data) > MAX_SVG_BYTES:
        return None
    readers = sorted(
        {r.reader for r in s.scalars(select(AuthoringReading).where(AuthoringReading.candidate_id == cand.id)) if r.ok}
    )
    return Candidate(
        version=cand.version,
        svg_sha256=hashlib.sha256(data).hexdigest(),
        svg_bytes=len(data),
        svg=svg,
        reviewed_by=readers,
    )


def status(s: Session, drawing_id: str) -> DrawingStatus:
    row = _row(s, drawing_id)
    request = SubmitDrawing.model_validate_json(row.request_json)
    run = s.get(AuthoringRun, row.authoring_run_id) if row.authoring_run_id else None
    agent = s.get(AgentRun, run.run_id) if run is not None and run.run_id else None
    # A background the request asked for stays; only the look's own ground is dropped.
    asked = request.definition.background != type(request.definition).model_fields["background"].default
    look = request.look.name if request.look and not asked else ""
    candidate = _candidate(s, run, look) if run is not None else None
    code: str | None = None
    detail: str | None = None
    if row.cancelled_at is not None:
        state = "cancelled"
    elif (
        agent is None
        or agent.status not in engine.TERMINAL_STATUSES
        or run is None
        or run.status not in engine.TERMINAL_STATUSES
    ):
        state = "running"  # a finished run's candidates are kept a moment after it ends: not a failure yet
    elif candidate is not None:
        state = "succeeded"
        if run.passed_candidate_id is None:
            code, detail = (
                "best_attempt",
                "No version passed the gate: this is the best attempt, for a person to judge.",
            )
    else:
        state = "failed"
        code = "no_passing_candidate" if agent.status == "done" else agent.status
        detail = "No version passed the gate." if agent.status == "done" else f"The run ended {agent.status}."
    spec_json = _canonical(request.definition.picture.model_dump(mode="json"))
    return DrawingStatus(
        id=row.uuid,
        target=row.target,
        status=state,  # pyright: ignore[reportArgumentType]
        created_at=row.created.isoformat(),
        updated_at=row.updated.isoformat(),
        attempt=row.attempts,
        max_attempts=request.budget.max_attempts,
        failure_code=code,
        failure_detail=detail,
        candidate=candidate if state == "succeeded" else None,
        authoring_run_id=row.authoring_run_id,
        agent_run_id=run.run_id if run is not None else None,
        definition_sha256=_digest(_canonical(request.definition.model_dump(mode="json"))),
        picture_spec_sha256=_digest(spec_json),
        models=request.models,
        budget=request.budget,
        cost_usd=float(agent.cost_usd) if agent is not None else 0.0,
        consumed=bool(row.consumed_by),
        consumed_by=row.consumed_by,
    )


def cancel(s: Session, drawing_id: str) -> DrawingStatus:
    row = _row(s, drawing_id)
    if row.consumed_by:
        raise ValueError("A consumed drawing cannot be cancelled.")
    current = status(s, drawing_id)
    if current.status == "running" and row.authoring_run_id:
        run = s.get(AuthoringRun, row.authoring_run_id)
        if run is not None and run.run_id:
            engine.fail_run(s, run.run_id, "Cancelled by the Etch caller.", commit=False)
    if row.cancelled_at is None and current.status in ("running", "failed"):
        row.cancelled_at = row.updated = _now()
    s.commit()
    return status(s, drawing_id)


def retry(s: Session, drawing_id: str) -> DrawingStatus:
    row = _row(s, drawing_id)
    current = status(s, drawing_id)
    if current.status not in ("failed", "cancelled"):
        raise ValueError("Only a failed or cancelled drawing can be retried.")
    if row.attempts >= current.max_attempts:
        raise ValueError("The drawing has used all its attempts.")
    request = SubmitDrawing.model_validate_json(row.request_json)
    run_id = _start(s, request, configuration())
    history = json.loads(row.previous_authoring_runs_json)
    history.append(row.authoring_run_id)
    row.previous_authoring_runs_json = json.dumps(history)
    row.authoring_run_id = run_id
    row.attempts += 1
    row.cancelled_at = None
    row.updated = _now()
    s.commit()
    return status(s, drawing_id)


def verdict(s: Session, drawing_id: str, body: DrawingVerdict) -> VerdictOut:
    """What a person made of the picture in Etch, kept with the authoring run that drew it."""
    current = status(s, drawing_id)
    if current.candidate is None or current.authoring_run_id is None:
        raise ValueError("Only a succeeded drawing can be judged.")
    if body.svg_sha256 != current.candidate.svg_sha256:
        raise ValueError("The verdict's SVG hash is not this drawing's candidate.")
    return verdicts.record(s, current.authoring_run_id, body, version=current.candidate.version, source="etch")


def consume(s: Session, drawing_id: str, receipt: ConsumeDrawing) -> DrawingStatus:
    """Etch says it stored this candidate as its own unapproved picture. The receipt is idempotent, never overwritten."""
    row = _row(s, drawing_id)
    current = status(s, drawing_id)
    if current.status != "succeeded" or current.candidate is None:
        raise ValueError("Only a succeeded drawing can be consumed.")
    ceiling = SubmitDrawing.model_validate_json(row.request_json).budget.max_cost_usd
    if current.cost_usd > ceiling:
        raise ValueError(
            "This run cost money; Etch accepts only zero-cost drawings."
            if ceiling == 0
            else f"This run cost ${current.cost_usd:.4f}, over the request's ${ceiling:.2f} ceiling."
        )
    if receipt.svg_sha256 != current.candidate.svg_sha256:
        raise ValueError("The receipt's SVG hash is not this drawing's candidate.")
    if row.consumed_by:
        if (row.consumed_by, row.consumed_candidate_id, row.consumed_sha256) != (
            receipt.picture_id,
            receipt.candidate_id,
            receipt.svg_sha256,
        ):
            raise ValueError("This drawing was already consumed with a different receipt.")
        return current
    row.consumed_by, row.consumed_candidate_id, row.consumed_sha256 = (
        receipt.picture_id,
        receipt.candidate_id,
        receipt.svg_sha256,
    )
    row.consumed_at = row.updated = _now()
    s.commit()
    return status(s, drawing_id)
