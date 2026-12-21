"""Etch's HTTP adapter over ordinary deferred authoring; Etch owns its picture records and approval."""

from __future__ import annotations

import datetime
import hashlib
import json
import secrets
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import SecretStr, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession
from strata_python.contracts import ApiModel
from strata_python.svg import Drawing, SvgValidationError

from strataagent import engine, settings
from strataagent.authoring import runner as authoring
from strataagent.authoring.kind import KINDS
from strataagent.authoring.kinds import diagram_svg
from strataagent.diagrams import svgsource
from strataagent.etch.adapter import adapter_digest, compile_brief, source_revision
from strataagent.etch.budget import BudgetProofError, ZeroCostClient
from strataagent.etch.contract import (
    Candidate,
    Checks,
    ConsumeDrawing,
    DrawingStatus,
    GateAssertion,
    ModelProof,
    Models,
    Provenance,
    SubmitDrawing,
)
from strataagent.models import AgentRun, AuthoringCandidate, AuthoringReading, AuthoringRun, EtchModelProof, EtchRequest

MAX_SVG_BYTES = 1024 * 1024


class EtchSettings(ApiModel):
    enabled: bool = False
    auth_token: SecretStr | None = None
    models_url: str | None = None
    catalogue_timeout_s: float = 10.0


def configuration() -> EtchSettings:
    """Opt-in application settings; an enabled empty token is never an anonymous service."""
    config = EtchSettings.model_validate_json(
        (Path(settings.SETTINGS.home()) / "etch-service.json").read_text(encoding="utf-8")
    )
    if config.auth_token is not None and not config.auth_token.get_secret_value():
        raise ValueError("An Etch service auth token cannot be empty.")
    if config.enabled and config.auth_token is None:
        raise ValueError("Enable Etch only with an auth token in etch-service.json.")
    return config


def configured() -> EtchSettings:
    path = Path(settings.SETTINGS.home()) / "etch-service.json"
    return configuration() if path.exists() else EtchSettings()


def digest(value: str | bytes) -> str:
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def request_for(row: EtchRequest) -> SubmitDrawing:
    from strataagent.etch.contract import Budget, DrawingDefinition, Look

    return SubmitDrawing(
        version=1,
        target=row.target,
        idempotency_key=row.idempotency_key,
        definition=DrawingDefinition.model_validate_json(row.definition_json),
        models=Models.model_validate_json(row.models_json),
        budget=Budget.model_validate_json(row.budget_json),
        look=Look.model_validate_json(row.look_json) if row.look_json else None,
        authoring_kind=cast("Literal['diagram_svg', 'diagram_shapes']", row.authoring_kind),
    )


def load(session: DbSession, public_id: str) -> EtchRequest:
    row = session.scalar(select(EtchRequest).where(EtchRequest.uuid == public_id))
    if row is None:
        raise KeyError(f"No Etch request has ID {public_id!r}.")
    return row


def run_for(session: DbSession, row: EtchRequest) -> AgentRun:
    if row.run_id is None:
        raise ValueError("An accepted request must name its ordinary authoring run.")
    return session.get_one(AgentRun, row.run_id)


def saved_for(session: DbSession, row: EtchRequest) -> AuthoringRun | None:
    return session.scalar(select(AuthoringRun).where(AuthoringRun.run_id == row.run_id))


def _create(session: DbSession, request: SubmitDrawing, reference: str) -> AgentRun:
    kind, brief = compile_brief(request.definition, authoring_kind=request.authoring_kind, look=request.look.name if request.look is not None else "")
    _, run = authoring.start_authoring(
        session,
        kind,
        brief,
        models=request.models.model_dump(),
        priority="high",
        budgets=engine.RunBudgets(
            max_cost_usd=0,
            max_tokens_in=request.budget.max_tokens_in,
            max_turns=request.budget.max_turns,
            require_free_cost=True,
        ),
        code_mode="off",
        context={"etch_request_id": reference},
    )
    return run


def accept(session: DbSession, request: SubmitDrawing) -> DrawingStatus:
    """Persist only. Neither the model route nor the catalogue is touched until the worker begins."""
    if not configured().enabled:
        raise ValueError("Etch submission is disabled.")
    reference = request.external_id or secrets.token_hex(16)
    frozen = request.model_dump(mode="json", exclude={"idempotency_key"})
    sha = digest(canonical(frozen))
    same = session.scalar(select(EtchRequest).where(EtchRequest.idempotency_key == request.idempotency_key))
    if request.external_id is not None:
        reused = session.scalar(select(EtchRequest).where(EtchRequest.uuid == request.external_id))
        if reused is not None and (reused.request_digest != sha or reused.idempotency_key != request.idempotency_key):
            raise ValueError("The external request ID already belongs to different request content.")
    if same is not None:
        if same.request_digest != sha or same.target != request.target:
            raise ValueError("The idempotency key already belongs to a different request.")
        return status(session, same.uuid, include_svg=False)
    run = _create(session, request, reference)
    stamp = datetime.datetime.now(datetime.UTC)
    row = EtchRequest(
        uuid=reference,
        idempotency_key=request.idempotency_key,
        schema_version=request.version,
        target=request.target,
        definition_json=request.definition.model_dump_json(),
        picture_spec_json=request.definition.picture.model_dump_json(),
        models_json=request.models.model_dump_json(),
        budget_json=request.budget.model_dump_json(),
        look_json=request.look.model_dump_json() if request.look is not None else None,
        authoring_kind=request.authoring_kind,
        request_digest=sha,
        created=stamp,
        updated=stamp,
        status="queued",
        attempts=1,
        run_id=run.id,
    )
    session.add(row)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()  # also removes the unused authoring run and its recorded source references
        original = session.scalar(select(EtchRequest).where(EtchRequest.idempotency_key == request.idempotency_key))
        if original is None or original.request_digest != sha:
            raise ValueError("The idempotency key already belongs to a different request.") from None
        return status(session, original.uuid, include_svg=False)
    return status(session, row.uuid, include_svg=False)


def _candidate_parts(artifact: object, kind: str) -> tuple[dict[str, Any], str]:
    """The saved authoring artifact and the source its own kind draws.

    Authoring candidates store SVG as text (and shapes as a drawing document), not as artifact-store hashes. The
    content hash below is for delivery identity only; no extra artifact or rendering lifecycle is introduced here.
    """
    if not isinstance(artifact, dict):
        raise ValueError("The candidate is not an authoring artifact object.")
    root = cast(dict[str, Any], artifact)
    if kind == "diagram_svg":
        source = root.get("svg")
        if not isinstance(source, str):
            raise ValueError("The diagram_svg candidate does not contain SVG source.")
        return root, source
    if kind == "diagram_shapes":
        return root, Drawing.model_validate(root).to_svg()
    raise ValueError("The Etch candidate does not belong to a supported drawing kind.")


def candidate_view(session: DbSession, row: EtchRequest, *, include_svg: bool) -> Candidate | None:
    """Read a passing candidate only after its persisted checks and a fresh real render."""
    if row.consumed_at or row.revoked_at:
        return None
    saved = saved_for(session, row)
    if saved is None or saved.status != "done" or saved.passed_candidate_id is None or saved.kind != row.authoring_kind:
        return None
    choice = session.get_one(AuthoringCandidate, saved.passed_candidate_id)
    if not choice.passed or choice.authoring_run_id != saved.id:
        return None
    brief = cast(dict[str, Any], json.loads(saved.brief_json))
    kind = KINDS[saved.kind]
    if kind.render is None:
        return None
    artifact, original = _candidate_parts(json.loads(choice.artifact_json), saved.kind)
    try:
        b = diagram_svg.diagram_brief(brief)
        source, svg_root = svgsource.normalise(original, b)
        if svgsource.refusals(svg_root, source, b):
            return None
        if len(source.encode()) > MAX_SVG_BYTES or choice.code_problems or kind.code_checks(brief, artifact):
            return None
        picture, media_type = kind.render(brief, artifact)
    except (TypeError, ValueError, SvgValidationError, LookupError, KeyError):
        return None
    if not picture.startswith(b"\x89PNG") or media_type != "image/png":
        return None
    readings = session.scalars(select(AuthoringReading).where(AuthoringReading.candidate_id == choice.id)).all()
    details = [(item, cast(dict[str, Any], json.loads(item.detail_json))) for item in readings]
    if not any(item.reader == "judge" and item.ok and detail.get("done") == "yes" for item, detail in details):
        return None
    if any(not item.ok for item, _ in details):
        return None
    gates = [
        GateAssertion(
            reader=item.reader[:40],
            passed=item.ok,
            done=detail.get("done") == "yes",
            finding=str(detail.get("finding") or detail.get("reason") or "")[:2000],
        )
        for item, detail in details
    ]
    reference = digest(source.encode())
    return Candidate(
        id=choice.id,
        version=choice.version,
        svg_sha256=reference,
        svg_bytes=len(source.encode()),
        svg=source if include_svg else None,
        checks=Checks(
            passes=True,
            problems=[],
            measurements=json.dumps(
                {"code_problems": choice.code_problems, "render_sha256": digest(picture), "render_bytes": len(picture)}
            ),
            artifact_record_present=True,
        ),
        gates=gates,
    )


def status(session: DbSession, public_id: str, *, include_svg: bool = True) -> DrawingStatus:
    row = load(session, public_id)
    request = request_for(row)
    run = run_for(session, row)
    if row.revoked_at is None and run.status in engine.TERMINAL_STATUSES:
        sync(session, run)
        session.refresh(row)
    previous = cast(list[int], json.loads(row.previous_agent_runs_json))
    provenance = Provenance(
        source_git_revision=source_revision(),
        authoring_kind=row.authoring_kind,
        authoring_revision=1,
        code_digest=adapter_digest(),
        picture_spec_sha256=digest(row.picture_spec_json),
        definition_sha256=digest(row.definition_json),
        request_digest=row.request_digest,
        models={
            proof.model: ModelProof.model_validate_json(proof.proof_json)
            for proof in session.scalars(select(EtchModelProof).where(EtchModelProof.request_id == row.id))
        },
        run_ids=[{"attempt": index + 1, "agent_run_id": value} for index, value in enumerate([*previous, row.run_id])],
    )
    candidate = candidate_view(session, row, include_svg=include_svg)
    return DrawingStatus(
        id=row.uuid,
        target=row.target,
        status="cancelled" if row.revoked_at is not None else row.status,
        created_at=_utc(row.created).isoformat(),
        updated_at=_utc(row.updated).isoformat(),
        attempt=row.attempts,
        max_attempts=request.budget.max_attempts,
        failure_code=row.failure_code,
        failure_detail=row.failure_detail,
        candidates=[candidate] if candidate is not None else [],
        consumed_by=row.consumed_by,
        consumed_at=_utc(row.consumed_at).isoformat() if row.consumed_at else None,
        revoked_at=_utc(row.revoked_at).isoformat() if row.revoked_at else None,
        definition_sha256=digest(row.definition_json),
        picture_spec_sha256=digest(row.picture_spec_json),
        models=request.models,
        budget=request.budget,
        cost_usd=run.cost_usd,
        consumed=row.consumed_at is not None,
        revoked=row.revoked_at is not None,
        provenance=provenance,
    )


def _utc(value: datetime.datetime | None) -> datetime.datetime:
    if value is None:
        raise ValueError("The durable Etch timestamps must be present.")
    return value if value.tzinfo is not None else value.replace(tzinfo=datetime.UTC)


def _touch(row: EtchRequest) -> None:
    row.updated = datetime.datetime.now(datetime.UTC)


def cancel(session: DbSession, public_id: str, *, reason: str = "Revoked by Etch.") -> DrawingStatus:
    row = load(session, public_id)
    if row.revoked_at is None:
        if row.consumed_at is not None:
            raise ValueError("Etch has already consumed its copy; it cannot be revoked here.")
        run = run_for(session, row)
        if run.status not in engine.TERMINAL_STATUSES:
            engine.fail_run(session, run.id, reason[:500])
        row.status = "cancelled"
        row.revoked_at = datetime.datetime.now(datetime.UTC)
        row.revocation_reason = reason[:500]
        row.failure_code = "revoked"
        row.failure_detail = reason[:1000]
        _touch(row)
        session.commit()
    return status(session, public_id, include_svg=False)


def retry(session: DbSession, public_id: str) -> DrawingStatus:
    row = load(session, public_id)
    request = request_for(row)
    run = run_for(session, row)
    if (
        row.revoked_at is not None
        or run.status not in engine.TERMINAL_STATUSES
        or candidate_view(session, row, include_svg=False)
    ):
        raise ValueError("Only an unrevoked, unsuccessful terminal request may be retried.")
    if row.attempts >= request.budget.max_attempts:
        raise ValueError("The frozen request has reached its attempt bound.")
    run = _create(session, request, public_id)
    row.previous_agent_runs_json = json.dumps([*cast(list[int], json.loads(row.previous_agent_runs_json)), row.run_id])
    row.run_id = run.id
    row.attempts += 1
    row.status = "queued"
    row.failure_code = None
    row.failure_detail = None
    _touch(row)
    session.commit()
    return status(session, public_id, include_svg=False)


def consume(session: DbSession, public_id: str, body: ConsumeDrawing) -> DrawingStatus:
    """Transfer a checked copy only. This never updates live artwork or Etch approval."""
    row = load(session, public_id)
    if row.consumed_at is not None:
        if row.consumed_by != body.picture_id:
            raise ValueError("The candidate has already been transferred to another picture.")
        return status(session, public_id, include_svg=False)
    candidate = candidate_view(session, row, include_svg=True)
    if candidate is None or candidate.id != body.candidate_id or candidate.svg_sha256 != body.svg_sha256:
        raise ValueError("Consumption must acknowledge the exact unapproved candidate and SVG digest.")
    row.consumed_by = body.picture_id
    row.consumed_at = datetime.datetime.now(datetime.UTC)
    _touch(row)
    session.commit()
    return status(session, public_id, include_svg=False)


def workload(run: AgentRun) -> bool:
    """Persisted ownership is restored before ordinary worker replay or finalization."""
    try:
        spec = engine.RunSpec.model_validate_json(run.spec_json)
    except ValidationError:
        return False
    return spec.context.get("workload") == authoring.WORKLOAD and isinstance(spec.context.get("etch_request_id"), str)


def bind_execution(session: DbSession, run: AgentRun, client: ZeroCostClient) -> None:
    """Set the attempt's monetary baseline before any operation is admitted, and retain the proof."""
    client.baseline_cost_usd = run.cost_usd
    client.before_execution(row.model)
    before_execution_proofs(session, run, client)


def execution_client(session: DbSession, run: AgentRun) -> ZeroCostClient:
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    row = load(session, str(spec.context.get("etch_request_id", "")))
    config = configured()
    if not config.enabled or row.revoked_at:
        raise BudgetProofError("Etch execution is disabled or the drawing was revoked.", code="execution_disabled")
    return ZeroCostClient(
        request_for(row).models.model_dump(), url=config.models_url or None, timeout=config.catalogue_timeout_s
    )


def step(session: DbSession, run: AgentRun, client: ZeroCostClient) -> None:
    """Both model creation and recovery use the same catalogue-gated client."""
    authoring.step_authoring(session, run.id, llm_client=client)


def sync(session: DbSession, run: AgentRun) -> None:
    if not workload(run):
        return
    reference = engine.RunSpec.model_validate_json(run.spec_json).context.get("etch_request_id")
    row = session.scalar(
        select(EtchRequest).where(EtchRequest.uuid == str(reference)).where(EtchRequest.run_id == run.id)
    )
    if row is None or row.revoked_at is not None:
        return
    _touch(row)
    if run.status in engine.TERMINAL_STATUSES:
        candidate = candidate_view(session, row, include_svg=False)
        row.status = "completed" if run.status == "done" and candidate is not None else "failed"
        row.failure_code = (
            None if candidate is not None else (run.status if run.status != "done" else "candidate_verification_failed")
        )
        row.failure_detail = (
            None
            if candidate is not None
            else (
                row.failure_detail
                or json.loads(run.outcome_json or "{}").get("error")
                or "The authoring engine did not complete a verified passing candidate."
            )[:1000]
        )
    else:
        row.status = "running" if run.status == "running" else "queued"
    session.commit()


def refuse(session: DbSession, run: AgentRun, error: BudgetProofError) -> None:
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    row = load(session, str(spec.context.get("etch_request_id", "")))
    if run.status not in engine.TERMINAL_STATUSES:
        # No admission attempt has succeeded, so no remote job can be abandoned to run unchecked.
        engine.fail_run(session, run.id, str(error))
    row.status = "failed"
    row.failure_code = error.code
    row.failure_detail = str(error)[:1000]
    _touch(row)
    session.commit()


def dispatch_one(session: DbSession, *, client: ZeroCostClient | None = None) -> bool:
    """Advance explicitly selected Etch work on the ordinary engine, including parked or interrupted turns."""
    candidates = session.scalars(
        select(AgentRun)
        .where(AgentRun.status.in_(["queued", "running", "waiting_llm", "waiting_tool"]))
        .order_by(AgentRun.id)
    ).all()
    run = next(
        (
            row
            for row in candidates
            if workload(row)
            and (row.status != "running" or engine.lease_expired(row))
            and (row.status != "waiting_tool" or _tool_ready(row))
        ),
        None,
    )
    if run is None:
        return False
    try:
        gated = client if client is not None else execution_client(session, run)
        bind_execution(session, run, gated)
        step(session, run, gated)
        record_proofs(session, run, gated)
    except BudgetProofError as error:
        session.rollback()
        refuse(session, run, error)
    session.refresh(run)
    sync(session, run)
    return True


def _tool_ready(run: AgentRun) -> bool:
    import time

    task = engine.pending_mcp_task(run)
    return task is None or time.time() >= min(task.poll_at, task.deadline)


def record_proofs(session: DbSession, run: AgentRun, client: ZeroCostClient) -> None:
    """Retain checked routing/cost evidence with no model prompts, URLs or credentials."""
    if not workload(run):
        return
    row = load(session, engine.RunSpec.model_validate_json(run.spec_json).context["etch_request_id"])
    for proof in client.last_proofs.values():
        expected = client.baseline_cost_usd
        current = run.cost_usd
        if abs(current - expected) > 1e-9:
            raise BudgetProofError("The recorded charge changed during a zero-cost attempt.", code="uncertain_model_charge")
        existing = session.scalar(
            select(EtchModelProof)
            .where(EtchModelProof.request_id == row.id, EtchModelProof.run_id == run.id)
            .where(EtchModelProof.model == proof.model)
        )
        if existing is None:
            session.add(EtchModelProof(request_id=row.id, run_id=run.id, model=proof.model, proof_json=proof.model_dump_json()))
        else:
            existing.proof_json = proof.model_dump_json()


# Resume proof persistence must complete when a step ends, not only on a future tick.


def before_execution_proofs(session: DbSession, run: AgentRun, client: ZeroCostClient) -> None:
    """Checkpoint evidence before opening the engine's transaction for a model turn."""
    record_proofs(session, run, client)
    session.commit()


def proof_for(client: ZeroCostClient) -> list[ModelProof]:
    """Return a snapshot for an execution test, not substitute evidence for a live proof."""
    return list(client.last_proofs.values())
