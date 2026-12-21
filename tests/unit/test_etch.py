"""Real database, HTTP, authoring-gate and catalogue tests for Etch's optional adapter.

The model transport is scripted locally. These tests exercise controls, not free-model quality.
"""

from __future__ import annotations

import concurrent.futures
import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest  # pyright: ignore[reportMissingImports]
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from strata_python.http_server import ScriptedServer

from strataagent import db, engine, llm, settings, worker
from strataagent.authoring import runner
from strataagent.authoring.tools import build_tool_group
from strataagent.etch import service
from strataagent.etch.adapter import compile_brief
from strataagent.etch.budget import BudgetProofError, ZeroCostClient
from strataagent.etch.contract import ConsumeDrawing, DrawingDefinition, Look, PictureSpec, SubmitDrawing
from strataagent.models import AgentRun, AuthoringRun, EtchModelProof, EtchRequest
from strataagent.server.app import create_app
from strataagent.tools import ToolContext

AUTHOR = "local-author"
JUDGE = "local-judge"
PRICES = {"in": 0.0, "out": 0.0, "cache_read": 0.0, "cache_write": 0.0}
PATHS = ("/api/catalogue", "/api/registry", "/api/roles/chat/models")


def metadata() -> list[dict[str, Any]]:
    return [
        {"models": [{"key": model, "name": model, "vision": True, **PRICES} for model in (AUTHOR, JUDGE)]},
        {
            "models": [
                {
                    "key": f"{model}-backend",
                    "kind": "local",
                    "model": model,
                    "runtime": "local-test-runtime",
                    "vision": True,
                    "leaves": False,
                    "inputs_leave_machine": False,
                    "allowance": False,
                }
                for model in (AUTHOR, JUDGE)
            ]
        },
        {"models": [{"key": f"{model}-backend", "model": model, "enabled": True} for model in (AUTHOR, JUDGE)]},
    ]


def install_metadata(server: ScriptedServer, docs: list[dict[str, Any]] | None = None) -> None:
    for path, payload in zip(PATHS, metadata() if docs is None else docs, strict=True):
        server.routes[("GET", path)] = []
        server.route("GET", path, payload)


def configure(enabled: bool = True, url: str | None = None) -> None:
    Path(settings.SETTINGS.home()).mkdir(parents=True, exist_ok=True)
    (Path(settings.SETTINGS.home()) / "etch-service.json").write_text(
        json.dumps(
            {
                "enabled": enabled,
                "auth_token": "test-only-secret",
                "models_url": url or "http://127.0.0.1:1",
                "catalogue_timeout_s": 0.2 if url else 0.01,
            }
        ),
        encoding="utf-8",
    )


def request(kind: str = "diagram_svg", **changes: object) -> SubmitDrawing:
    data: dict[str, Any] = {
        "version": 1,
        "target": "hen-farm",
        "idempotency_key": "client-request-1",
        "definition": {
            "version": 1,
            "key": "hen-farm",
            "picture": {
                "kind": "diagram",
                "elements": [{"id": "barn", "what": "a red rectangular barn"}, {"id": "hen", "what": "a small cream hen"}],
                "relations": ["hen is left of barn"],
                "labels": ["hen", "barn"],
                "forbidden": [],
                "canvas": {"width": 300, "height": 160},
                "alt": "A labelled hen to the left of a barn.",
            },
            "palette": {"hen": "#f0e0c0", "barn": "#b04030", "ink": "#202020"},
        },
        "models": {"author": AUTHOR, "judge": JUDGE},
        "budget": {"max_turns": 12, "max_attempts": 2},
        "look": {"name": "clean-technical", "title": "Technical", "licence": "CC0", "attribution": "Test example"},
        "authoring_kind": kind,
    }
    data.update(changes)
    return SubmitDrawing.model_validate(data)


def actual_run(s: Session, drawing_id: str) -> AgentRun:
    return service.run_for(s, service.load(s, drawing_id))


def source_svg(good: bool = True) -> str:
    barn_id = "barn" if good else "other"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 160" width="300" height="160">'
        f'<g id="{barn_id}"><rect x="170" y="40" width="100" height="80" fill="#b04030"/></g>'
        '<g id="hen"><rect x="40" y="80" width="40" height="40" fill="#f0e0c0"/></g>'
        '<text id="hen_label" x="35" y="145" font-size="14" fill="#202020">hen</text>'
        '<text id="barn_label" x="170" y="145" font-size="14" fill="#202020">barn</text></svg>'
    )


def prepare(s: Session, drawing_id: str, root: Path, *, good: bool = True) -> None:
    """Use the ordinary authoring session to code-check a persisted reader verdict."""
    run = actual_run(s, drawing_id)
    spec = engine.RunSpec.model_validate_json(run.spec_json)
    state = runner.rebuild_session(run, spec, s)
    ctx = ToolContext(session=s, run_id=run.id, artifact_root=root)
    group = build_tool_group(state, ctx)
    if spec.context["kind"] == "diagram_svg":
        result = group.execute(ctx, "write", {"artifact": {"svg": source_svg(good)}})
    else:
        artifact = {
            "width": 300,
            "height": 160,
            "shapes": [
                {"id": "barn", "kind": "rect", "params": {"x": 170, "y": 40, "w": 100, "h": 80}, "fill": "#b04030"},
                {"id": "hen", "kind": "rect", "params": {"x": 40, "y": 80, "w": 40, "h": 40}, "fill": "#f0e0c0"},
                {"id": "hen_label", "kind": "text", "params": {"x": 35, "y": 145, "font_size": 14, "text": "hen"}, "fill": "#202020"},
                {"id": "barn_label", "kind": "text", "params": {"x": 170, "y": 145, "font_size": 14, "text": "barn"}, "fill": "#202020"},
            ]
        }
        if not good:
            artifact["shapes"][0]["id"] = "other"
        result = group.execute(ctx, "write", {"artifact": artifact})
    assert not result.is_error, result.text
    assert state.candidates
    detail = {"done": "yes", "verdict": "better" if good else "worse", "reason": "scripted judge, not a quality evaluation"}
    state.record_reading("judge", good, detail)
    state.apply_judgement(kept=good, done=good)
    state.record_if_passed()
    assert bool(state.passed) is good
    # Saved through the same terminal-run finalizer used by the real worker. The verdict
    # stays in the session only until saved; this fixture does not pretend it was a live model.
    from strataagent.authoring import candidates

    candidates.save_run(s, state, run_id=run.id, status="done", models=state.models)
    engine.finish_run(s, run.id, status="done", outcome={"status": "done"})
    runner.finalize_run(s, run, root=root)
    row = service.load(s, drawing_id)
    assert row.status == "queued"  # poll/sync, not this fixture, owns request status.
    assert s.query(AuthoringRun).filter_by(run_id=run.id).one().passed_candidate_id is not None


def test_optional_http_submission_is_deferred_authenticated_and_idempotent(db_env: str) -> None:
    configure()
    with TestClient(create_app()) as client:
        headers = {"Authorization": "Bearer test-only-secret"}
        assert client.post("/api/etch/drawings", json=request().model_dump(mode="json")).status_code == 401
        first = client.post("/api/etch/drawings", json=request().model_dump(mode="json"), headers=headers)
        assert first.status_code == 202, first.text
        body = first.json()
        assert body["status"] == "queued"
        assert body["attempt"] == 1
        assert body["candidates"] == []
        assert body["live_candidate"] is False
        assert body["cost_usd"] == 0
        assert client.get(f"/api/etch/drawings/{body['id']}", headers=headers).json()["id"] == body["id"]
        same = client.post("/api/etch/drawings", json=request().model_dump(mode="json"), headers=headers)
        assert same.json()["id"] == body["id"]
        altered = request().model_dump(mode="json")
        altered["target"] = "different-target"
        assert client.post("/api/etch/drawings", json=altered, headers=headers).status_code == 400
        with db.session() as s:
            actual = actual_run(s, body["id"])
            assert actual.status == "queued"
            assert actual.model == AUTHOR
            assert engine.RunSpec.model_validate_json(actual.spec_json).budgets.require_free_cost is True
            assert engine.RunSpec.model_validate_json(actual.spec_json).budgets.max_cost_usd == 0
            assert s.query(EtchRequest).count() == 1
    configure(enabled=False)
    with TestClient(create_app()) as client:
        assert client.post("/api/etch/drawings", json=request().model_dump(mode="json")).status_code in (404, 405)
        assert "/api/etch/drawings" not in client.get("/openapi.json").json()["paths"]


def test_bounded_request_contract_and_semantic_rejection() -> None:
    assert list(request().definition.picture.model_dump()) == [
        "kind", "elements", "relations", "labels", "forbidden", "canvas", "alt"
    ]
    assert set(Look.model_fields) == {"id", "revision", "name", "title", "licence", "attribution"}
    for update in ({"execute": True}, {"concept": "wrong-contract"}):
        bad = request().model_dump(mode="json")
        bad.update(update)
        with pytest.raises(ValueError, match="[Ee]xtra|[Ff]orbidden"):
            SubmitDrawing.model_validate(bad)
    updates: list[dict[str, object]] = [
        {"kind": "process"},
        {"canvas": {"width": 300, "height": 160, "color_mode": "RGB"}},
        {"elements": [{"id": "barn", "what": "barn", "geometry": "not-an-element-contract"}]},
        {"canvas": {"width": 3, "height": 160}},
    ]
    for update in updates:
        body = request().model_dump(mode="json")
        cast(dict[str, object], body["definition"])["picture"].update(update)
        with pytest.raises(ValueError):
            SubmitDrawing.model_validate(body)
    for model in ("", "free", "free:local", f"{AUTHOR}|{JUDGE}", "claude-haiku-5-5-api | local"):
        body = request().model_dump(mode="json")
        cast(dict[str, object], body["models"])["author"] = model
        with pytest.raises(ValueError, match="exact model IDs"):
            SubmitDrawing.model_validate(body)
    for budget in ({"max_cost_usd": 1.0}, {"require_free_cost": False}, {"max_attempts": 100}):
        body = request().model_dump(mode="json")
        cast(dict[str, object], body["budget"]).update(budget)
        with pytest.raises(ValueError):
            SubmitDrawing.model_validate(body)
    _, brief = compile_brief(request().definition, look="clean-technical")
    assert brief["elements"][0]["what"] == "a red rectangular barn"
    assert brief["spec"]["intent"] == request().definition.picture.alt
    assert brief["relations"][0]["relation"] == "left_of"
    assert "early" not in str(brief)
    definition = request().definition.model_dump()
    for element, relation in ([], []), ([{"id": "hen", "what": "hen"}], ["hen is left of barn"]):
        definition["picture"]["elements"] = element
        definition["picture"]["relations"] = relation
        with pytest.raises(ValueError):
            compile_brief(DrawingDefinition.model_validate(definition))


def test_zero_cost_proof_refuses_before_any_model_request(http_server: ScriptedServer) -> None:
    install_metadata(http_server)
    client = ZeroCostClient({"author": AUTHOR, "judge": JUDGE}, url=http_server.url)
    client.before_execution(AUTHOR)
    assert client.last_proofs[AUTHOR].local_only is True
    assert client.last_proofs[AUTHOR].prices == PRICES
    assert not [entry for entry in http_server.requests if entry.path not in PATHS]


def test_zero_cost_gate_rejects_paid_cloud_and_unknown_before_completion(http_server: ScriptedServer) -> None:
    def mutate(kind: str, docs: list[dict[str, Any]]) -> None:
        if kind == "runtime":
            docs[1]["models"][0].update(runtime="")
        elif kind == "exports":
            docs[1]["models"][0].update(inputs_leave_machine=True)
        elif kind == "paid":
            docs[0]["models"][0].update(out=0.3)
        elif kind == "missing_price":
            docs[0]["models"][0].pop("cache_read")
        elif kind == "no_backend":
            docs[1]["models"].clear()
        else:
            docs[2]["models"].clear()

    for kind in ("runtime", "exports", "paid", "missing_price", "no_backend", "no_route", "malformed"):
        docs = metadata() if kind != "malformed" else [{"models": None}, {}, {}]
        if kind != "malformed":
            mutate(kind, docs)
        install_metadata(http_server, docs)
        guard = ZeroCostClient({"author": AUTHOR, "judge": JUDGE}, url=http_server.url)
        with pytest.raises(BudgetProofError, match="zero-cost evidence|not an object|malformed"):
            guard.complete(llm.LlmRequest(model=AUTHOR))
    assert not [entry for entry in http_server.requests if entry.path not in PATHS]


def test_worker_refusal_is_durable_and_no_default_worker_polls(
    db_session: Session, tmp_path: Path, http_server: ScriptedServer
) -> None:
    configure(url=http_server.url)
    docs = metadata()
    docs[0]["models"][0]["out"] = 0.01
    install_metadata(http_server, docs)
    accepted = service.accept(db_session, request())
    assert not worker.tick(db_session, artifact_root=tmp_path)
    assert actual_run(db_session, accepted.id).status == "queued"
    assert worker.tick(db_session, artifact_root=tmp_path, etch=True)
    shown = service.status(db_session, accepted.id, include_svg=False)
    assert shown.failure_code == "model_not_cost_free", (shown.failure_detail, actual_run(db_session, accepted.id).outcome_json)
    assert actual_run(db_session, accepted.id).status == "failed"
    assert "no job was submitted" in (shown.failure_detail or "")
    assert not [entry for entry in http_server.requests if entry.path not in PATHS]


def test_cancel_retry_consume_revoke_and_svg_rejection(db_session: Session, tmp_path: Path) -> None:
    configure()
    first = service.accept(db_session, request())
    assert service.cancel(db_session, first.id).status == "cancelled"
    assert service.cancel(db_session, first.id).revoked is True
    with pytest.raises(ValueError, match="unrevoked"):
        service.retry(db_session, first.id)
    assert actual_run(db_session, first.id).status == "failed"
    second = service.accept(db_session, request(idempotency_key="another-request"))
    prepare(db_session, second.id, tmp_path)
    shown = service.status(db_session, second.id)
    assert shown.status == "completed"
    assert shown.candidates[0].svg is not None
    assert shown.candidates[0].svg.endswith("</svg>")
    assert shown.candidates[0].checks.passes
    assert shown.live_candidate is False
    receipt = ConsumeDrawing(
        picture_id="etch-picture-17", candidate_id=shown.candidates[0].id, svg_sha256=shown.candidates[0].svg_sha256
    )
    consumed = service.consume(db_session, second.id, receipt)
    assert consumed.consumed is True
    assert consumed.consumed_by == "etch-picture-17"
    with pytest.raises(ValueError, match="already consumed"):
        service.cancel(db_session, second.id)
    assert service.consume(db_session, second.id, receipt).consumed
    failed = service.accept(db_session, request(idempotency_key="bad-drawing"))
    prepare(db_session, failed.id, tmp_path, good=False)
    assert service.status(db_session, failed.id).failure_code == "candidate_verification_failed"
    assert service.retry(db_session, failed.id).attempt == 2
    service.cancel(db_session, failed.id)
    with pytest.raises(ValueError, match="unrevoked"):
        service.retry(db_session, failed.id)
    limited = service.accept(db_session, request(idempotency_key="limited", budget={"max_attempts": 1}))
    prepare(db_session, limited.id, tmp_path, good=False)
    service.sync(db_session, actual_run(db_session, limited.id))
    with pytest.raises(ValueError, match="attempt bound"):
        service.retry(db_session, limited.id)


def test_shapes_candidate_is_render_checked_and_transfer_never_approves(db_session: Session, tmp_path: Path) -> None:
    configure()
    drawing = service.accept(db_session, request(kind="diagram_shapes", idempotency_key="shapes"))
    prepare(db_session, drawing.id, tmp_path)
    result = service.status(db_session, drawing.id)
    assert result.status == "completed"
    assert result.candidates[0].svg is not None
    assert result.candidates[0].svg.startswith("<svg")
    assert result.candidates[0].state == "candidate_unapproved"
    assert not result.revoked


def test_concurrent_idempotency_leaves_no_orphan_run(db_session: Session) -> None:
    configure()
    with db.session():
        pass  # Migrate once before either writer enters; migration itself is not the race under test.
    body = request().model_dump_json()
    barrier = threading.Barrier(2)

    def submit() -> tuple[int | None, int]:
        barrier.wait()
        with Session(bind=db_session.get_bind()) as s:
            try:
                return service.accept(s, SubmitDrawing.model_validate_json(body)).attempt, s.query(AgentRun).count()
            except IntegrityError:
                return None, s.query(AgentRun).count()

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: submit(), range(2)))
    assert {attempt for attempt, _ in outcomes} == {1, None} or {attempt for attempt, _ in outcomes} == {1}
    with db.session() as s:
        assert s.query(EtchRequest).count() == 1
        assert s.query(AgentRun).count() == 1
        assert s.query(AuthoringRun).count() == 1


def test_same_external_reference_cannot_be_reused_with_another_body(db_session: Session) -> None:
    configure()
    initial = service.accept(db_session, request())
    other = request(idempotency_key="other-key").model_dump(mode="json")
    other["external_id"] = initial.id
    with pytest.raises(ValueError, match="external request ID"):
        service.accept(db_session, SubmitDrawing.model_validate(other))
    assert db_session.query(EtchRequest).count() == 1
    assert db_session.query(AgentRun).count() == 1
