"""Unit tests for Stage 2 batch `round-review` triage, verdict persistence, HTTP routes, CLI, and refinement handoff."""

import datetime
import json
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import cli, db, engine, worker
from strataagent.authoring import runner as authoring_runner
from strataagent.authoring.kinds import round_template as rt
from strataagent.models import AgentRun, RoundTriageVerdict
from strataagent.roundreview import findings as fnd
from strataagent.roundreview import harness as rr
from strataagent.roundreview import triage

CAPS: dict[str, Any] = {
    "generators": [
        {
            "ref": "flashtap.pool_pick",
            "version": 1,
            "allowed_mechanics": ["select_one"],
            "allowed_scoring": ["option_match"],
            "params_schema": {"type": "object"},
            "data_schema": {"type": "object"},
            "extensions_schema": {"type": "object"},
            "placeholders": ["word"],
        }
    ],
    "input_sources": ["etch"],
    "snapshots": {"curriculum_bundle": "s1"},
}


def _spec(tid: str, band: str = "") -> dict[str, Any]:
    sched: dict[str, Any] = {"band_override": band} if band else {}
    return {
        "schema_version": 1,
        "id": tid,
        "role": "practice",
        "title": tid.replace("_", " ").title(),
        "description": "Test template",
        "generator": {"ref": "flashtap.pool_pick", "version": 1, "params": {}, "data": {}},
        "wording": {"prompt": "Where is {word}?", "success": "Yes!", "wrong": "Try again."},
        "steps": [{"label": "s0", "scaffolding": "supported", "choices": 2, "aids": {}, "params": {}, "traps": []}],
        "scheduling": sched,
    }


def _detail(
    tid: str,
    *,
    status: str = "draft",
    version: int = 1,
    content_hash: str = "hash1",
    band: str = "",
    review_summary: dict[str, Any] | None = None,
    has_live: bool = False,
) -> dict[str, Any]:
    ver_obj = {
        "template_id": tid,
        "version": version,
        "content_hash": content_hash,
        "author": "migration",
        "author_run_id": None,
        "review_summary": review_summary,
        "spec": _spec(tid, band),
    }
    return {
        "id": tid,
        "status": status,
        "live_version": version if has_live or status == "live" else None,
        "latest_version": version,
        "note": "",
        "live": ver_obj if has_live or status == "live" else None,
        "latest": ver_obj,
    }


@contextmanager
def _fake_flashtap(
    details: dict[str, dict[str, Any]],
    *,
    verify_response: tuple[int, Any] = (200, {"ok": True, "issues": []}),
) -> Generator[tuple[str, list[dict[str, Any]]]]:
    seen: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, payload: Any) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            seen.append({"method": "GET", "path": self.path})
            path, _, query = self.path.partition("?")
            if path == "/api/v1/templates/capabilities":
                self._send(200, CAPS)
                return
            if path == "/api/v1/templates":
                want_status = None
                for pair in query.split("&"):
                    if pair.startswith("status="):
                        want_status = pair.split("=", 1)[1]
                rows = [
                    {
                        "id": d["id"],
                        "status": d["status"],
                        "live_version": d["live_version"],
                        "latest_version": d["latest_version"],
                        "note": "",
                    }
                    for d in details.values()
                    if want_status is None or d["status"] == want_status
                ]
                self._send(200, rows)
                return
            if path.startswith("/api/v1/templates/"):
                tid = path.removeprefix("/api/v1/templates/").split("/", 1)[0]
                if tid in details:
                    self._send(200, details[tid])
                    return
            self._send(404, {"detail": "not found"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else None
            seen.append({"method": "POST", "path": self.path, "body": body})
            if self.path.endswith("/verify"):
                self._send(*verify_response)
                return
            self._send(404, {"detail": "not found"})

        def log_message(self, format: str, *args: Any) -> None:
            del format, args

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", seen
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)


def _review_res(
    run_id: int,
    *,
    summary: str = "clean",
    findings: list[fnd.Finding] | None = None,
    cost: float = 0.05,
    resolved_model: str = "claude-haiku-5-5-api",
) -> rr.RoundReviewResult:
    now = datetime.datetime(2026, 12, 21, tzinfo=datetime.UTC)
    return rr.RoundReviewResult(
        run=engine.RunSummary(
            id=run_id,
            template_name="round-review.review",
            template_version=1,
            status="done",
            priority="high",
            model=resolved_model,
            resolved_model=resolved_model,
            pending_llm_job_id=None,
            parent_run_id=None,
            pipeline_run_id=None,
            stage_name=None,
            turns=4,
            tokens_in=100,
            tokens_out=50,
            cache_read=0,
            cache_write=0,
            cost_usd=cost,
            outcome=None,
            created=now,
            updated=now,
        ),
        kind="matching",
        rounds=2,
        summary=summary,
        findings=findings or [],
    )


def _sanity_ok(problems: list[str] | None = None) -> dict[str, Any]:
    return {
        "wording_clear": True,
        "nothing_given_away": True,
        "feedback_teaches": True,
        "safe_and_true": True,
        "problems": problems or [],
        "verdict": "pass",
    }


def _finding(
    severity: str = "major", category: str = "ambiguous", *, word_change: dict[str, str] | None = None
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "round": "r1",
        "severity": severity,
        "category": category,
        "title": "Sample finding",
        "body": "Learners may be confused by this tile.",
        "evidence": "Saw r1 screenshot and tried option a.",
        "suggestion": "Tighten wording.",
    }
    if word_change is not None:
        out["word_change"] = word_change
    return out


def test_model_family_band_and_sorting() -> None:
    assert triage.model_family("claude-haiku-5-5-api") == "anthropic"
    assert triage.model_family("free:gemini-3.8-flash-api>free") == "google"
    assert triage.model_family("small:glm-5.3-opencode-go-api") == "zhipu"
    assert triage.model_family("free:nemotron-3.5-super-vl-free-opencode") == "nvidia"
    assert triage.model_family("free:muse-ember-1.1-api") == "meta"
    assert triage.model_family("gpt-5-mini") == "openai"
    assert triage.model_family("custommodel-v1") == "custommodel"

    assert triage.normalize_band("b2") == "B2"
    assert triage.normalize_band("B9") == ""
    assert triage.normalize_band(None) == ""
    assert triage.extract_band({"band": "b0"}) == "B0"
    assert triage.extract_band(_detail("x", band="B4")) == "B4"
    assert triage.extract_band(_detail("x")) == ""

    assert triage.is_unreviewed(_detail("a", review_summary=None)) is True
    assert triage.is_unreviewed(_detail("a", review_summary={"review_provenance": "unreviewed_legacy"})) is True
    assert triage.is_unreviewed(_detail("a", review_summary={"ok": True, "errors": 0})) is True
    assert triage.is_unreviewed(_detail("a", review_summary={"perfect_review": True})) is False
    assert triage.is_unreviewed(_detail("a", review_summary={"review": {"completed": True}})) is False

    items = [
        _detail("draft_b3", status="draft", band="B3"),
        _detail("live_rev_b0", status="live", band="B0", review_summary={"triage_bucket": "clean_with_notes"}),
        _detail("draft_b0_rev", status="draft", band="B0", review_summary={"perfect_review": True}),
        _detail("draft_b0_unrev", status="draft", band="B0"),
        _detail("live_unrev_b5", status="live", band="B5"),
        _detail("live_unrev_b1", status="live", band="B1"),
        _detail("draft_noband", status="draft"),
    ]
    ordered = [x["id"] for x in triage.sort_templates(items)]
    assert ordered == [
        "live_unrev_b1",
        "live_unrev_b5",
        "draft_b0_unrev",
        "draft_b0_rev",
        "live_rev_b0",
        "draft_b3",
        "draft_noband",
    ]


def test_classify_verdict_covers_every_bucket_and_precedence() -> None:
    clean_verify: dict[str, Any] = {"ok": True, "issues": []}
    # Spotless across 2 distinct model families -> perfect_review
    assert triage.classify_verdict(
        verify_report=clean_verify,
        render_issues=[],
        pass1_completed=True,
        pass1_findings=[],
        pass2_completed=True,
        pass2_findings=[],
        sanity_result=_sanity_ok(),
        model_families=["anthropic", "google"],
    ) == ("perfect_review", True)

    # Nits hold nothing back; a minor finding beside them still does.
    nit, minor = {"severity": "nit"}, {"severity": "minor"}
    for found, want in (([nit], ("perfect_review", True)), ([nit, minor], ("clean_with_notes", False))):
        assert (
            triage.classify_verdict(
                verify_report=clean_verify,
                render_issues=[],
                pass1_completed=True,
                pass1_findings=found,
                pass2_completed=True,
                pass2_findings=[nit],
                sanity_result=_sanity_ok(),
                model_families=["anthropic", "google"],
            )
            == want
        )

    # Spotless with only 1 model family (or same family twice, or unknown family) -> clean_with_notes, never perfect_review
    assert triage.classify_verdict(
        verify_report=clean_verify,
        render_issues=[],
        pass1_completed=True,
        pass1_findings=[],
        pass2_completed=True,
        pass2_findings=[],
        sanity_result=_sanity_ok(),
        model_families=["anthropic", "anthropic"],
    ) == ("clean_with_notes", False)
    assert triage.classify_verdict(
        verify_report=clean_verify,
        render_issues=[],
        pass1_completed=True,
        pass1_findings=[],
        pass2_completed=True,
        pass2_findings=[_finding("major", "feedback")],
        sanity_result=_sanity_ok(),
        model_families=["anthropic", "google"],
    ) == ("template_curable", False)
    assert triage.classify_verdict(
        verify_report=clean_verify,
        render_issues=[],
        pass1_completed=True,
        pass1_findings=[],
        pass2_completed=True,
        pass2_findings=[_finding("major", "words")],
        sanity_result=_sanity_ok(),
        model_families=["anthropic", "google"],
    ) == ("upstream_content", False)
    assert triage.classify_verdict(
        verify_report=clean_verify,
        render_issues=[],
        pass1_completed=True,
        pass1_findings=[],
        pass2_completed=True,
        pass2_findings=[_finding("minor", "other")],
        sanity_result=_sanity_ok(),
        model_families=["anthropic", "google"],
    ) == ("clean_with_notes", False)
    assert triage.classify_verdict(
        verify_report=clean_verify,
        render_issues=[],
        pass1_completed=True,
        pass1_findings=[],
        pass2_completed=False,
        pass2_findings=[],
        sanity_result=_sanity_ok(),
        model_families=["anthropic", "google"],
    ) == ("template_curable", False)
    # Missing `ok` field in verify report counts as an error (never spotless)
    assert triage.classify_verdict(
        verify_report={"detail": "bad request"},
        render_issues=[],
        pass1_completed=True,
        pass1_findings=[],
        sanity_result=_sanity_ok(),
        model_families=["anthropic"],
    ) == ("template_curable", False)
    assert triage.model_family("unknown") == ""
    assert triage.model_family("") == ""

    # Verify warning or minor finding or sanity problem note -> clean_with_notes
    assert triage.classify_verdict(
        verify_report={"ok": True, "issues": [{"code": "DIST_SLOT_BIAS", "severity": "warning"}]},
        render_issues=[],
        pass1_completed=True,
        pass1_findings=[],
        sanity_result=_sanity_ok(),
        model_families=["anthropic"],
    ) == ("clean_with_notes", False)
    assert triage.classify_verdict(
        verify_report=clean_verify,
        render_issues=[],
        pass1_completed=True,
        pass1_findings=[_finding("minor", "other")],
        sanity_result=_sanity_ok(["plural phrasing"]),
        model_families=["anthropic"],
    ) == ("clean_with_notes", False)

    # Template-curable: verify error, blocking render defect, major finding, incomplete review, failed sanity
    for kwargs in (
        {
            "verify_report": {"ok": False, "issues": [{"code": "WORDING_SYNTAX", "severity": "error"}]},
            "render_issues": [],
            "pass1_completed": True,
            "pass1_findings": [],
            "sanity_result": _sanity_ok(),
        },
        {
            "verify_report": clean_verify,
            "render_issues": [{"code": "TEXT_OR_TILE_CLIPPED", "severity": "error"}],
            "pass1_completed": True,
            "pass1_findings": [],
            "sanity_result": _sanity_ok(),
        },
        {
            "verify_report": clean_verify,
            "render_issues": [],
            "pass1_completed": True,
            "pass1_findings": [_finding("major", "feedback")],
            "sanity_result": _sanity_ok(),
        },
        {
            "verify_report": clean_verify,
            "render_issues": [],
            "pass1_completed": False,
            "pass1_findings": [],
            "sanity_result": _sanity_ok(),
        },
        {
            "verify_report": clean_verify,
            "render_issues": [],
            "pass1_completed": True,
            "pass1_findings": [],
            "sanity_result": {**_sanity_ok(), "feedback_teaches": False},
        },
        {
            "verify_report": {"ok": False, "issues": []},
            "render_issues": [],
            "pass1_completed": True,
            "pass1_findings": [],
            "sanity_result": _sanity_ok(),
        },
    ):
        assert triage.classify_verdict(**kwargs, model_families=["anthropic"]) == ("template_curable", False)

    # Upstream content: missing picture/skill/clip or word_change finding
    assert triage.classify_verdict(
        verify_report={"ok": False, "issues": [{"code": "REF_UNKNOWN_PICTURE", "severity": "error"}]},
        render_issues=[],
        pass1_completed=True,
        pass1_findings=[],
        sanity_result=_sanity_ok(),
        model_families=["anthropic"],
    ) == ("upstream_content", False)
    assert triage.classify_verdict(
        verify_report=clean_verify,
        render_issues=[],
        pass1_completed=True,
        pass1_findings=[_finding("major", "words", word_change={"word": "cat", "change": "alias", "detail": "kitty"})],
        sanity_result=_sanity_ok(),
        model_families=["anthropic"],
    ) == ("upstream_content", False)

    # Code bug beats upstream content and template_curable
    assert triage.classify_verdict(
        verify_report={
            "ok": False,
            "issues": [
                {"code": "SWEEP_CRASH", "severity": "error"},
                {"code": "REF_UNKNOWN_PICTURE", "severity": "error"},
            ],
        },
        render_issues=[],
        pass1_completed=True,
        pass1_findings=[],
        sanity_result=_sanity_ok(),
        model_families=["anthropic"],
    ) == ("code_bug", False)
    assert triage.classify_verdict(
        verify_report=clean_verify,
        render_issues=[{"code": "CONSOLE_ERROR", "severity": "error"}],
        pass1_completed=True,
        pass1_findings=[_finding("major", "words")],
        sanity_result=_sanity_ok(),
        model_families=["anthropic"],
    ) == ("code_bug", False)


def test_batch_triage_ordering_second_model_budget_and_concurrency(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    details = {
        "draft_b2": _detail("draft_b2", status="draft", band="B2", content_hash="h2"),
        "live_b5": _detail("live_b5", status="live", band="B5", content_hash="h5"),
        "draft_b0": _detail("draft_b0", status="draft", band="B0", content_hash="h0"),
        "live_b0_rev": _detail(
            "live_b0_rev", status="live", band="B0", content_hash="hr", review_summary={"perfect_review": True}
        ),
    }
    with _fake_flashtap(details) as (base, _seen):
        # Same model family or solver conflict rejected up front
        with pytest.raises(ValueError, match="different model family"):
            triage.run_batch_triage(
                db_session,
                triage.TriageBatchIn(
                    flashtap_url=base, model="claude-haiku-5-5-api", second_model="claude-sonnet-5-5-api"
                ),
            )
        with pytest.raises(ValueError, match="distinct from --solver-model"):
            triage.run_batch_triage(
                db_session,
                triage.TriageBatchIn(
                    flashtap_url=base,
                    model="claude-haiku-5-5-api",
                    second_model="gemini-3.8-flash-api",
                    solver_model="free:gemini-3.8-flash-api",
                ),
            )
        with pytest.raises(ValueError, match="distinct from --model"):
            triage.run_batch_triage(
                db_session,
                triage.TriageBatchIn(
                    flashtap_url=base,
                    model="claude-haiku-5-5-api",
                    solver_model="free:claude-haiku-5-5-api",
                ),
            )

        called: list[tuple[str, str]] = []
        seq = iter(range(1, 30))

        def fake_verify(_url: str, tid: str, _v: int, _seeds: int) -> dict[str, Any]:
            if tid == "draft_b2":
                return {"ok": False, "issues": [{"code": "WORDING_SYNTAX", "severity": "error", "message": "bad"}]}
            return {"ok": True, "issues": []}

        def fake_kit(tid: str, _v: int, _spec: dict[str, Any], out: Path) -> tuple[Path, list[dict[str, Any]]]:
            p = out / tid
            p.mkdir(parents=True, exist_ok=True)
            return p, []

        def fake_review(_s: Session, kit_dir: Path, *, model: str, **_kw: Any) -> rr.RoundReviewResult:
            called.append((kit_dir.name, model))
            findings = [fnd.Finding.model_validate(_finding("major", "feedback"))] if kit_dir.name == "draft_b0" else []
            return _review_res(next(seq), findings=findings, cost=0.10, resolved_model=model)

        def fake_sanity(_tid: str, _spec: dict[str, Any], _model: str) -> dict[str, Any]:
            return {**_sanity_ok(), "cost_usd": 0.01}

        # Sequential with limit=3, only_unreviewed=True
        batch = triage.run_batch_triage(
            db_session,
            triage.TriageBatchIn(
                flashtap_url=base,
                only_unreviewed=True,
                limit=3,
                model="claude-haiku-5-5-api",
                second_model="gemini-3.8-flash-api",
                solver_model="free:nemotron-3.5-super-vl-free-opencode",
                max_cost_usd=0.50,
            ),
            verify_fn=fake_verify,
            kit_fn=fake_kit,
            review_fn=fake_review,
            sanity_fn=fake_sanity,
        )
        # Order: live_b5 (live unreviewed) -> draft_b0 (B0) -> draft_b2 (B2); live_b0_rev excluded
        assert batch.total_candidates == 3
        assert batch.processed == 3
        assert batch.stopped_reason == ""
        assert [v.template_id for v in batch.verdicts] == ["live_b5", "draft_b0", "draft_b2"]
        # Second model ran ONLY for spotless live_b5, not draft_b0 (had finding) or draft_b2 (verify error)
        assert called == [
            ("live_b5", "claude-haiku-5-5-api"),
            ("live_b5", "gemini-3.8-flash-api"),
            ("draft_b0", "claude-haiku-5-5-api"),
            ("draft_b2", "claude-haiku-5-5-api"),
        ]
        assert batch.verdicts[0].verdict == "perfect_review"
        assert batch.verdicts[0].perfect_review is True
        assert batch.verdicts[0].model_families == ["anthropic", "google"]
        assert batch.verdicts[1].verdict == "template_curable"
        assert batch.verdicts[2].verdict == "template_curable"
        assert batch.spent_usd == pytest.approx(0.43)
        assert batch.spent_usd <= 0.50

        # If pass 2 falls back to the same family as pass 1, never certify perfect_review
        same_family_batch = triage.run_batch_triage(
            db_session,
            triage.TriageBatchIn(
                flashtap_url=base,
                status="live",
                only_unreviewed=True,
                model="claude-haiku-5-5-api",
                second_model="gemini-3.8-flash-api",
                solver_model="free:nemotron-3.5-super-vl-free-opencode",
            ),
            verify_fn=fake_verify,
            kit_fn=fake_kit,
            review_fn=lambda _s, _k, *, model, **_kw: _review_res(
                next(seq), cost=0.05, resolved_model="claude-sonnet-5-5-api"
            ),
            sanity_fn=lambda _t, _s, _m: _sanity_ok(),
        )
        assert same_family_batch.verdicts[0].perfect_review is False
        assert same_family_batch.verdicts[0].verdict == "clean_with_notes"
        assert same_family_batch.verdicts[0].model_families == ["anthropic"]

        # Upsert updates same (template_id, version, content_hash) instead of duplicating;
        # budget reservation stops before oversubscribing max_cost_usd
        assert len(triage.list_verdicts(db_session, template_id="live_b5")) == 1
        batch_cap = triage.run_batch_triage(
            db_session,
            triage.TriageBatchIn(
                flashtap_url=base,
                only_unreviewed=True,
                model="claude-haiku-5-5-api",
                solver_model="free:nemotron-3.5-super-vl-free-opencode",
                max_cost_usd=0.11,
            ),
            verify_fn=fake_verify,
            kit_fn=fake_kit,
            review_fn=fake_review,
            sanity_fn=fake_sanity,
        )
        assert batch_cap.stopped_reason == "budget_cap"
        assert batch_cap.processed == 1
        assert batch_cap.skipped == 2
        assert batch_cap.spent_usd <= 0.11
        assert len(triage.list_verdicts(db_session, template_id="live_b5")) == 1

        # Cost from completed pass 1 is still debited when sanity_fn raises
        def boom_sanity(_t: str, _s: dict[str, Any], _m: str) -> dict[str, Any]:
            raise RuntimeError("sanity failed")

        err_cost = triage.run_batch_triage(
            db_session,
            triage.TriageBatchIn(
                flashtap_url=base,
                only_unreviewed=True,
                limit=1,
                model="claude-haiku-5-5-api",
                solver_model="free:nemotron-3.5-super-vl-free-opencode",
            ),
            verify_fn=fake_verify,
            kit_fn=fake_kit,
            review_fn=fake_review,
            sanity_fn=boom_sanity,
        )
        assert err_cost.processed == 0
        assert err_cost.errors == [{"template_id": "live_b5", "error": "sanity failed"}]
        assert err_cost.spent_usd == pytest.approx(0.10)

        # Concurrent execution with real sessions + per-item error capture
        def flaky_review(_s: Session, kit_dir: Path, *, model: str, **_kw: Any) -> rr.RoundReviewResult:
            if kit_dir.name == "draft_b2":
                raise RuntimeError("boom on b2")
            return _review_res(next(seq), cost=0.02)

        with db.sessions() as sf:
            conc = triage.run_batch_triage(
                db_session,
                triage.TriageBatchIn(
                    flashtap_url=base,
                    band="B0",
                    concurrency=2,
                    model="claude-haiku-5-5-api",
                ),
                verify_fn=fake_verify,
                kit_fn=fake_kit,
                review_fn=flaky_review,
                sanity_fn=fake_sanity,
                session_factory=sf,
            )
            assert conc.total_candidates == 2
            assert {v.template_id for v in conc.verdicts} == {"draft_b0", "live_b0_rev"}
            conc_err = triage.run_batch_triage(
                db_session,
                triage.TriageBatchIn(flashtap_url=base, status="draft", concurrency=2, model="claude-haiku-5-5-api"),
                verify_fn=fake_verify,
                kit_fn=fake_kit,
                review_fn=flaky_review,
                sanity_fn=fake_sanity,
                session_factory=sf,
            )
            assert conc_err.errors == [{"template_id": "draft_b2", "error": "boom on b2"}]
            assert [v.template_id for v in conc_err.verdicts] == ["draft_b0"]


def test_refinement_handoff_http_routes_and_cli(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    details = {"matching": _detail("matching", status="live", version=2, content_hash="abc123", band="B1")}
    with _fake_flashtap(details) as (base, seen), db.session() as db_session:
        verdict = triage.upsert_verdict(
            db_session,
            template_id="matching",
            version=2,
            content_hash="abc123",
            band="B1",
            template_status="live",
            verdict="template_curable",
            perfect_review=False,
            verify_errors=0,
            verify_warnings=1,
            render_defects=1,
            review_findings=1,
            sanity_ok=True,
            sanity_problems=1,
            model_families=["anthropic"],
            findings=[_finding("major", "feedback")],
            detail={
                "flashtap_url": base,
                "verify_issues": [
                    {
                        "stage": "distribution",
                        "code": "DIST_SLOT_BIAS",
                        "severity": "warning",
                        "path": "/steps/0",
                        "message": "biased",
                    }
                ],
                "render_issues": [{"round": "r1", "severity": "error", "code": "OVERLAP", "message": "tiles overlap"}],
                "sanity_problems": ["check phrasing"],
            },
            review_run_ids=[9],
            cost_usd=0.04,
        )

        # Invalid band filter is rejected on GET list
        assert client.get("/api/round-review/triage", params={"band": "B9"}).status_code == 400

        # HTTP list & get & 404
        assert (
            client.get(
                "/api/round-review/triage",
                params={"verdict": "template_curable", "band": "B1", "status": "live", "template_id": "matching"},
            ).json()[0]["id"]
            == verdict.id
        )
        assert client.get(f"/api/round-review/triage/{verdict.id}").json()["template_id"] == "matching"
        assert client.get("/api/round-review/triage/999999").status_code == 404

        # HTTP POST routes enforce configured FLASHTAP_URL origin (rejecting unapproved/unconfigured destinations)
        monkeypatch.delenv("FLASHTAP_URL", raising=False)
        assert client.post(f"/api/round-review/triage/{verdict.id}/refine", json={}).status_code == 400
        assert (
            client.post("/api/round-review/triage", json={"flashtap_url": "http://127.0.0.1:9999"}).status_code == 400
        )
        monkeypatch.setenv("FLASHTAP_URL", base)
        assert client.post("/api/round-review/triage", json={"band": "easy"}).status_code == 400
        assert (
            client.post(
                f"/api/round-review/triage/{verdict.id}/refine", json={"flashtap_url": "http://evil.invalid"}
            ).status_code
            == 400
        )
        with pytest.raises(ValueError, match="Cannot override version"):
            triage.queue_refinement(db_session, verdict_id=verdict.id, version=99)

        # One-click refine via HTTP queues a worker-ready round_template run pre-loaded from DB + findings
        resp = client.post(f"/api/round-review/triage/{verdict.id}/refine", json={"max_turns": 12})
        assert resp.status_code == 200
        data = resp.json()
        assert data["template_id"] == "matching"
        assert data["starting_version"] == 2
        assert data["starting_content_hash"] == "abc123"
        assert data["status"] == "queued"
        assert "tiles overlap" in data["request"]
        assert "DIST_SLOT_BIAS" in data["request"]
        assert "Sample finding" in data["request"]
        assert "check phrasing" in data["request"]

        run = db_session.get(AgentRun, data["run_id"])
        assert run is not None
        spec = engine.RunSpec.model_validate_json(run.spec_json)
        assert spec.context["kind"] == "round_template"
        assert spec.context["brief"]["starting_revision"]["version"] == 2
        assert spec.context["brief"]["base_template"]["id"] == "matching"
        public_brief = rt.ROUND_TEMPLATE.public(spec.context["brief"])
        assert "_flashtap_url" not in public_brief
        assert "source_url" not in public_brief["starting_revision"]
        # Confirm worker tool rebuild succeeds with no mismatch
        rebuilt = authoring_runner.tools_for_run(run)
        assert rebuilt is not None
        # Verdict row records refinement_run_id
        db_session.expire_all()
        refreshed = db_session.get(RoundTriageVerdict, verdict.id)
        assert refreshed is not None
        assert refreshed.refinement_run_id == run.id

        # CLI `round-review refine` by template id and verdict id
        monkeypatch.setattr(db, "session", lambda: _ctx(db_session))
        assert cli.main(["round-review", "refine", "matching", "--flashtap-url", base, "--json"]) == 0
        cli_out = json.loads(capsys.readouterr().out)
        assert cli_out["template_id"] == "matching"
        assert any(c["path"] == "/api/v1/templates/matching" for c in seen)

        assert cli.main(["round-review", "refine", str(verdict.id)]) == 0
        assert "queued refinement run #" in capsys.readouterr().out

        # HTTP POST /api/round-review/triage exercises the batch endpoint end to end
        monkeypatch.setattr(triage, "_default_make_kit", lambda tid, _v, _s, out: (out / tid, []))
        monkeypatch.setattr(triage, "_default_review", lambda _s, _k, **_kw: _review_res(101, cost=0.01))
        monkeypatch.setattr(triage, "_default_sanity", lambda _t, _s, _m: _sanity_ok())
        batch_resp = client.post(
            "/api/round-review/triage",
            json={"solver_model": "free:nemotron-3.5-super-vl-free-opencode", "limit": 1},
        )
        assert batch_resp.status_code == 200
        batch_json = batch_resp.json()
        assert batch_json["processed"] == 1
        assert batch_json["verdicts"][0]["template_id"] == "matching"

        # execute=True invokes worker.step_one on the newly queued refinement run
        stepped: list[int] = []
        monkeypatch.setattr(
            worker,
            "step_one",
            lambda s, rid: stepped.append(rid) or _review_res(rid, cost=0.0).run,
        )
        exec_resp = client.post(f"/api/round-review/triage/{verdict.id}/refine", json={"execute": True, "max_turns": 4})
        assert exec_resp.status_code == 200
        assert stepped == [exec_resp.json()["run_id"]]

        # CLI `round-review --templates`
        monkeypatch.setattr(triage, "_default_make_kit", lambda tid, _v, _s, out: (out / tid, []))
        monkeypatch.setattr(triage, "_default_review", lambda _s, _k, **_kw: _review_res(101, cost=0.01))
        monkeypatch.setattr(triage, "_default_sanity", lambda _t, _s, _m: _sanity_ok())
        summary_dir = tmp_path / "triage-out"
        assert (
            cli.main(
                [
                    "round-review",
                    "--templates",
                    "--flashtap-url",
                    base,
                    "--solver-model",
                    "free:nemotron-3.5-super-vl-free-opencode",
                    "--out",
                    str(summary_dir),
                ]
            )
            == 0
        )
        assert (summary_dir / "triage-summary.json").is_file()
        assert "clean_with_notes" in capsys.readouterr().out

        # Re-triage with changed findings clears stale refinement_run_id
        changed = triage.upsert_verdict(
            db_session,
            template_id="matching",
            version=2,
            content_hash="abc123",
            band="B1",
            template_status="live",
            verdict="clean_with_notes",
            perfect_review=False,
            verify_errors=0,
            verify_warnings=0,
            render_defects=0,
            review_findings=0,
            sanity_ok=True,
            sanity_problems=0,
            model_families=["anthropic"],
            findings=[],
            detail={"flashtap_url": base},
            review_run_ids=[10],
            cost_usd=0.02,
        )
        assert changed.refinement_run_id is None

        # _default_verify rejects HTTP 400 error body lacking ok/issues
        with pytest.raises(ValueError, match="http"):
            triage.resolve_flashtap_url("ftp://bad.invalid")
        with _fake_flashtap({}, verify_response=(400, {"detail": "bad verify request"})) as (empty_base, _):
            bad_report = triage._default_verify(empty_base, "missing", 1, 10)
            assert bad_report["ok"] is False
            assert bad_report["issues"][0]["code"] == "VERIFY_REQUEST_FAILED"
            assert "bad verify request" in bad_report["issues"][0]["message"]

        # CLI error branches
        with pytest.raises(SystemExit):
            cli.main(["round-review"])
        with pytest.raises(SystemExit):
            cli.main(["round-review", "refine"])
        monkeypatch.delenv("FLASHTAP_URL", raising=False)
        with pytest.raises(SystemExit, match="FLASHTAP_URL"):
            cli.main(["round-review", "--templates"])

        # Ensure DB query round-trips all rows
        assert len(list(db_session.scalars(select(RoundTriageVerdict)))) == 1


@contextmanager
def _ctx(s: Session) -> Generator[Session]:
    yield s
