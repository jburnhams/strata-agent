"""Unit tests for the universal `round_template` authoring kind (Phase 4B) and backward compatibility."""

import base64
import json
import subprocess
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, ClassVar, cast

import numpy as np
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import clients, engine, llm, settings
from strataagent.authoring import runner, saved, templatesearch
from strataagent.authoring.kind import KINDS, ReaderContext, ToolBinding
from strataagent.authoring.kinds import round_spec as rs
from strataagent.authoring.kinds import round_template as rt
from strataagent.models import AgentRun, Artifact, AuthoringChoice, ProblemReport
from strataagent.roundreview import kit as kitlib
from strataagent.roundreview import saved as rr_saved
from strataagent.tools import ToolContext

BRIEF: dict[str, Any] = {"template_id": "matching", "request": "Ask 'Where is the ...?'"}
TEMPLATE: dict[str, Any] = {
    "schema_version": 1,
    "id": "matching",
    "role": "practice",
    "title": "Matching",
    "description": "Find the named picture",
    "generator": {"ref": "flashtap.pool_pick", "version": 1, "params": {}, "data": {}},
    "wording": {"prompt": "Where is the {word}?", "success": "Yes!", "wrong": "Not quite."},
    "steps": [{"label": "2 choices", "scaffolding": "supported", "choices": 2, "aids": {}, "params": {}, "traps": []}],
}
CAPS: dict[str, Any] = {
    "generators": [
        {
            "ref": "flashtap.pool_pick",
            "version": 1,
            "allowed_mechanics": ["select_one"],
            "allowed_scoring": ["option_match"],
            "params_schema": {"type": "object", "properties": {"names_mode": {"type": "string"}}},
            "data_schema": {"type": "object"},
            "extensions_schema": {"type": "object"},
            "placeholders": ["word", "label"],
        }
    ],
    "input_sources": ["etch", "taxonomy:learning/picture-words"],
    "snapshots": {"curriculum_bundle": "abc123", "etch_manifest": "def456"},
}
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def _done(out: str = "", err: str = "", code: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, out, err)


@contextmanager
def _loopback_flashtap(
    routes: dict[tuple[str, str], Any],
) -> Generator[tuple[str, list[dict[str, Any]]]]:
    """Minimal real loopback HTTP server standing in for Flashtap's template endpoints."""
    seen: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def _handle(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length).decode("utf-8") if length else ""
            body = json.loads(raw) if raw else None
            seen.append({"method": method, "path": self.path, "body": body})
            handler = routes.get((method, self.path))
            if handler is None:
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"detail": "not found"}).encode("utf-8"))
                return
            status, payload = handler(body) if callable(handler) else handler
            encoded = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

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


def test_brief_helpers_shape_and_patch() -> None:
    assert rt._template_id({"template_id": "matching"}) == "matching"
    assert rt._template_id({"mode": "colours"}) == "colours"
    with pytest.raises(ValueError, match="template_id"):
        rt._template_id({})
    assert rt._verify_seeds(BRIEF) == 200
    assert rt._verify_seeds({**BRIEF, "verify_seeds": 50}) == 50
    with pytest.raises(ValueError, match="verify_seeds"):
        rt._verify_seeds({**BRIEF, "verify_seeds": 0})
    assert rt._review_seeds(BRIEF) == 2
    assert rt._review_seeds({**BRIEF, "review_seeds": 4}) == 4
    with pytest.raises(ValueError, match="review_seeds"):
        rt._review_seeds({**BRIEF, "review_seeds": 0})

    assert rt.shape_problems(TEMPLATE) == []
    assert rt.shape_problems({}) == ["the artifact is a non-empty RoundTemplate JSON object"]
    assert rt.shape_problems("nope") == ["the artifact is a non-empty RoundTemplate JSON object"]
    assert rt.shape_problems({"schema_version": 2, "id": "  "}) == [
        "`schema_version` must be 1",
        "`id` must be a non-empty string",
    ]

    patched, errs = rt.apply_patch(
        BRIEF, TEMPLATE, {"changes": [{"before": "Find the named picture", "after": "Tap the named picture"}]}
    )
    assert errs == []
    assert patched["description"] == "Tap the named picture"

    same, errs = rt.apply_patch(BRIEF, TEMPLATE, {})
    assert same is TEMPLATE
    assert errs == ["give at least one change"]
    _, errs = rt.apply_patch(BRIEF, TEMPLATE, {"changes": [{"before": "missing", "after": "x"}]})
    assert "found 0" in errs[0]
    _, errs = rt.apply_patch(BRIEF, TEMPLATE, {"changes": [{"before": '"description": "', "after": '"description": '}]})
    assert "invalid JSON" in errs[0]
    # Replace object braces into a JSON list to verify non-object rejection
    _, errs = rt.apply_patch(BRIEF, {"a": 1}, {"changes": [{"before": '{\n  "a": 1\n}', "after": "[1]"}]})
    assert errs == ["the edit leaves the template as something other than a JSON object"]


@pytest.fixture(autouse=True)
def _no_restart_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rt, "RESTART_WAITS", ())


def test_capabilities_loading_over_cli_and_http(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[tuple[str, ...]] = []

    def fake_cli(*args: str, **_k: Any) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return _done(json.dumps(CAPS))

    monkeypatch.setattr(rt, "flashtap_cli", fake_cli)
    got, prov = rt.load_capabilities(BRIEF)
    assert got == CAPS
    assert calls == [("templates", "capabilities", "--json")]
    assert prov["command"] == "flashtap templates capabilities --json"
    assert "flashtap.pool_pick@1" in rt._capabilities_summary(CAPS)

    many = {
        "generators": [{"ref": f"gen.{i}", "version": 1} for i in range(10)],
        "input_sources": ["etch"],
        "snapshots": {},
    }
    assert "+2 more" in rt._capabilities_summary(many)

    monkeypatch.setattr(rt, "flashtap_cli", lambda *a, **k: _done("not json"))
    with pytest.raises(RuntimeError, match="invalid JSON"):
        rt.load_capabilities(BRIEF)
    monkeypatch.setattr(rt, "flashtap_cli", lambda *a, **k: _done("", "boom", 2))
    with pytest.raises(RuntimeError, match="boom"):
        rt.load_capabilities(BRIEF)
    monkeypatch.setattr(rt, "flashtap_cli", lambda *a, **k: _done(json.dumps({"unexpected": True})))
    with pytest.raises(RuntimeError, match="generators"):
        rt.load_capabilities(BRIEF)

    with _loopback_flashtap({("GET", "/api/v1/templates/capabilities"): (200, CAPS)}) as (base, seen):
        http_caps, http_prov = rt.load_capabilities({**BRIEF, "_flashtap_url": base})
    assert http_caps == CAPS
    assert http_prov["url"] == f"{base}/api/v1/templates/capabilities"
    assert seen[0]["path"] == "/api/v1/templates/capabilities"


def test_missing_flashtap_checkout_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, "authoring_flashtap_dir", lambda: str(tmp_path))
    with pytest.raises(RuntimeError, match="authoring_flashtap_dir"):
        rt.flashtap_cli("templates", "capabilities", "--json")


def test_kind_sources_injects_capabilities_and_template_sources(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen_cmds: list[tuple[str, ...]] = []
    exe = tmp_path / ".venv" / "bin" / "flashtap"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(settings, "authoring_flashtap_dir", lambda: str(tmp_path))

    def fake(*args: str, **_k: Any) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(args)
        if args[:2] == ("templates", "capabilities"):
            return _done(json.dumps(CAPS))
        out = Path(args[args.index("--out") + 1])
        (out / "sources.json").write_text(
            json.dumps(
                [
                    {"name": "kind-dossier", "why": "skills", "media_type": "application/json", "text": "{}"},
                    {"name": "word-table", "why": "words", "media_type": "text/markdown", "text": "| cat |"},
                ]
            ),
            encoding="utf-8",
        )
        return _done()

    monkeypatch.setattr(rt, "flashtap_cli", fake)
    # 1. With base_template -> uses --template-file
    got = rt.kind_sources({**BRIEF, "base_template": TEMPLATE})
    assert [s.name for s in got] == ["generators", "capabilities", "schema", "kind-dossier", "word-table"]
    assert seen_cmds[1][:3] == ("kinds", "sources", "--template-file")
    assert json.loads(got[1].text)["generators"][0]["placeholders"] == ["word", "label"]

    # 2. Without base_template -> DB fallback `flashtap kinds sources <template_id>`
    seen_cmds.clear()
    got2 = rt.kind_sources(BRIEF)
    assert [s.name for s in got2] == ["generators", "capabilities", "schema", "kind-dossier", "word-table"]
    assert seen_cmds[1][:3] == ("kinds", "sources", "matching")

    # 3. Brand-new template not in DB yet keeps `capabilities`
    def fake_missing(*args: str, **_k: Any) -> subprocess.CompletedProcess[str]:
        if args[:2] == ("templates", "capabilities"):
            return _done(json.dumps(CAPS))
        return _done("", "not found", 2)

    monkeypatch.setattr(rt, "flashtap_cli", fake_missing)
    got3 = rt.kind_sources(BRIEF)
    assert [s.name for s in got3] == ["generators", "capabilities", "schema"]

    # 3b. A new template whose brief names its skills gets their dossier too
    def fake_skills(*args: str, **_k: Any) -> subprocess.CompletedProcess[str]:
        if "--skill" in args:
            seen_cmds.append(args)
            row = {"name": "kind-dossier", "why": "skills", "media_type": "application/json", "text": "{}"}
            (Path(args[args.index("--out") + 1]) / "sources.json").write_text(json.dumps([row]), encoding="utf-8")
            return _done()
        return fake_missing(*args)

    monkeypatch.setattr(rt, "flashtap_cli", fake_skills)
    seen_cmds.clear()
    got3b = rt.kind_sources({**BRIEF, "skills": ["english.a", {"id": "english.b"}]})
    assert [s.name for s in got3b] == ["generators", "capabilities", "schema", "kind-dossier"]
    assert seen_cmds[-1][:6] == ("kinds", "sources", "--skill", "english.a", "--skill", "english.b")
    monkeypatch.setattr(rt, "flashtap_cli", fake_missing)

    # 4. Explicit base_template failure raises instead of swallowing
    with pytest.raises(RuntimeError, match="template sources could not be made"):
        rt.kind_sources({**BRIEF, "base_template": TEMPLATE})

    # 5. HTTP-only mode without local Flashtap checkout still returns capabilities
    monkeypatch.setattr(settings, "authoring_flashtap_dir", lambda: str(tmp_path / "absent"))
    with _loopback_flashtap({("GET", "/api/v1/templates/capabilities"): (200, CAPS)}) as (base, _seen):
        got4 = rt.kind_sources({**BRIEF, "_flashtap_url": base})
    assert [s.name for s in got4] == ["generators", "capabilities", "schema"]


def test_verification_report_formatting_and_gating(monkeypatch: pytest.MonkeyPatch) -> None:
    report_fail: dict[str, Any] = {
        "ok": False,
        "mode": "draft",
        "template_id": "matching",
        "content_hash": "hash1",
        "snapshots": {"curriculum_bundle": "abc"},
        "duration_ms": 120,
        "steps": [],
        "issues": [
            {
                "code": "WORDING_UNKNOWN_PLACEHOLDER",
                "severity": "error",
                "stage": "generator",
                "path": "/wording/prompt",
                "step": 0,
                "seed": 42,
                "message": "Placeholder '{animal}' is not declared.",
                "hint": "Use one of: {word}, {label}.",
            },
            {
                "code": "DIST_SLOT_BIAS",
                "severity": "warning",
                "stage": "distribution",
                "path": "/steps/0",
                "step": 0,
                "seed": None,
                "message": "Mild slot variance.",
                "hint": "",
            },
        ],
    }
    seen_cmds: list[tuple[str, ...]] = []
    monkeypatch.setattr(
        rt, "flashtap_cli", lambda *a, **k: seen_cmds.append(a) or _done(json.dumps(report_fail), code=1)
    )
    problems = rt.code_checks(BRIEF, TEMPLATE)
    assert seen_cmds[0][:3] == ("templates", "verify", "--file")
    assert "--mode" in seen_cmds[0]
    assert "draft" in seen_cmds[0]
    assert "--seeds" in seen_cmds[0]
    assert "200" in seen_cmds[0]
    assert "--json" in seen_cmds[0]
    assert problems == [
        (
            "generator:WORDING_UNKNOWN_PLACEHOLDER",
            "/wording/prompt (step=0, seed=42): Placeholder '{animal}' is not declared. Hint: Use one of: {word}, {label}.",
        )
    ]

    # Warnings alone pass; ok=false with no error issues still fails defensively; id mismatch fails
    report_warn = {**report_fail, "ok": True, "issues": [report_fail["issues"][1]]}
    assert rt.format_verification_issues(report_warn, expected_id="matching") == []
    assert rt.format_verification_issues(report_warn, expected_id="colours")[0][0] == "id"
    assert rt.format_verification_issues({"ok": False, "issues": []}, expected_id="matching") == [
        ("verify", "verification reported ok=false without error issues")
    ]

    # Non-JSON crash output surfaced cleanly
    monkeypatch.setattr(rt, "flashtap_cli", lambda *a, **k: _done("not json", "boom traceback", 2))
    assert rt.code_checks(BRIEF, TEMPLATE) == [("verify", "boom traceback")]

    # Real loopback HTTP verify (including 400 returning VerificationReport JSON)
    with _loopback_flashtap({("POST", "/api/v1/templates/verify"): (400, report_fail)}) as (base, seen):
        http_problems = rt.code_checks({**BRIEF, "_flashtap_url": base}, TEMPLATE)
    assert http_problems == problems
    assert seen[0]["body"] == {"spec": TEMPLATE, "mode": "draft", "seeds": 200}

    # Artifact id mismatch caught even if report omitted template_id
    monkeypatch.setattr(rt, "flashtap_cli", lambda *a, **k: _done(json.dumps({"ok": True, "issues": []})))
    assert rt.code_checks(BRIEF, {**TEMPLATE, "id": "other"})[0][0] == "id"


def test_review_kit_uses_template_save_without_spec_files_and_loads_render_checks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[Any] = []
    monkeypatch.setenv("FLASHTAP_SPEC_FILES", "/should/be/removed.toml")
    envs: list[dict[str, str]] = []

    def fake_flashtap(*args: str, env: dict[str, str] | None = None, **_k: Any) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        if env is not None:
            envs.append(env)
        if args[:2] == ("templates", "save"):
            return _done(json.dumps({"version": {"version": 3}}))
        kit_dir = Path(args[args.index("--out") + 1]) / "matching"
        kit_dir.mkdir(parents=True, exist_ok=True)
        (kit_dir / "kit.json").write_text(
            json.dumps(
                {
                    "kit_version": 1,
                    "render_issues": [{"code": "CONSOLE_ERROR", "severity": "error", "message": "boom"}],
                    "rounds": [
                        {
                            "id": "r1",
                            "url": "review/round?template=matching&version=9&seed=1&level=0",
                            "render_checks": [{"code": "IMG_ZERO_SIZE", "severity": "major", "message": "0x0 img"}],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        return _done()

    def fake_node(argv: list[str], **_k: Any) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        kit_dir = Path(argv[3])
        (kit_dir / "render-checks.json").write_text(
            json.dumps({"rounds": {"r1": [{"code": "OVERLAP", "severity": "warning", "message": "tight gap"}]}}),
            encoding="utf-8",
        )
        return _done()

    @contextmanager
    def fake_srv(home: Path) -> Generator[str]:
        calls.append(("serve", home))
        yield "http://127.0.0.1:9999"

    monkeypatch.setattr(rt, "flashtap_cli", fake_flashtap)
    monkeypatch.setattr(rt, "_server", fake_srv)
    monkeypatch.setattr(rt.subprocess, "run", fake_node)

    kit_dir, render_issues = rt.make_kit(BRIEF, TEMPLATE, tmp_path, shots=True, author_run_id="42")
    assert kit_dir == tmp_path / "matching"
    assert "version=3&" in json.loads((kit_dir / "kit.json").read_text())["rounds"][0]["url"]
    assert calls[0][:3] == ("kinds", "kit", "--template-file")
    assert calls[1][:3] == ("templates", "save", "--file")
    assert "--author" in calls[1]
    assert "strata-agent" in calls[1]
    assert "--author-run-id" in calls[1]
    assert "42" in calls[1]
    assert "FLASHTAP_SPEC_FILES" not in envs[0]
    assert envs[0]["FLASHTAP_HOME"] == str(tmp_path / "home")
    assert calls[2] == ("serve", tmp_path / "home")
    assert calls[3][:2] == ["node", "scripts/review-shots.mjs"]
    assert {i["code"] for i in render_issues} == {"CONSOLE_ERROR", "IMG_ZERO_SIZE", "OVERLAP"}

    # --template <id>@<version> mode
    calls.clear()
    rt.make_kit(BRIEF, TEMPLATE, tmp_path / "saved", shots=False, template_ref="matching@3")
    assert calls[0][:4] == ("kinds", "kit", "--template", "matching@3")

    # Failure cases
    monkeypatch.setattr(rt.subprocess, "run", lambda *a, **k: _done("", "no chromium", 1))
    with pytest.raises(RuntimeError, match="screenshots"):
        rt.make_kit(BRIEF, TEMPLATE, tmp_path / "failshots", shots=True)
    monkeypatch.setattr(
        rt, "flashtap_cli", lambda *a, **k: _done("", "save failed", 1) if a[:2] == ("templates", "save") else _done()
    )
    with pytest.raises(RuntimeError, match="throwaway Flashtap home"):
        rt.make_kit(BRIEF, TEMPLATE, tmp_path / "failsave", shots=True)
    monkeypatch.setattr(rt, "flashtap_cli", lambda *a, **k: _done("", "bad kit", 2))
    with pytest.raises(RuntimeError, match="review kit could not be made"):
        rt.make_kit(BRIEF, TEMPLATE, tmp_path / "failkit", shots=False)


def test_throwaway_server_never_sets_spec_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FLASHTAP_SPEC_FILES", "/legacy.toml")
    started: list[Any] = []

    class Proc:
        def poll(self) -> int | None:
            return None

        def terminate(self) -> None:
            started.append("terminated")

        def wait(self, timeout: int) -> None:
            started.append("waited")

        def kill(self) -> None:
            started.append("killed")

    def popen(argv: list[str], env: dict[str, str], **_k: Any) -> Proc:
        started.append((argv[1], env.get("FLASHTAP_SPEC_FILES"), env["FLASHTAP_HOME"]))
        return Proc()

    class Ok:
        def __enter__(self) -> "Ok":
            return self

        def __exit__(self, *a: Any) -> bool:
            return False

    monkeypatch.setattr(rt.subprocess, "Popen", popen)
    monkeypatch.setattr(rt.urllib.request, "urlopen", lambda url, timeout: Ok())
    monkeypatch.setattr(rt, "_flashtap_dir", lambda: tmp_path)
    with rt._server(tmp_path / "home") as base:
        assert base.startswith("http://127.0.0.1:")
    assert started[0] == ("serve", None, str(tmp_path / "home"))
    assert started[-3:] == ["terminated", "waited", "killed"]


def test_review_and_sanity_readers_and_render_issue_gating(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from strata_python.clients import models

    from strataagent import db
    from strataagent.roundreview import harness as rr

    seen: dict[str, Any] = {}

    class Res:
        summary = "ok"
        findings: ClassVar[list[Any]] = []
        solver_disagreed: ClassVar[list[str]] = ["r1"]
        notes: ClassVar[list[str]] = []
        not_looked: ClassVar[list[str]] = ["r2: no answer"]

    @contextmanager
    def fake_session() -> Generator[object]:
        yield object()

    render_issues = [{"round": "r1", "severity": "error", "code": "IMG_ZERO_SIZE", "message": "0x0 img"}]
    monkeypatch.setattr(db, "session", fake_session)
    monkeypatch.setattr(rt, "make_kit", lambda b, a, out, **kw: seen.update(kw) or (out / "matching", render_issues))
    monkeypatch.setattr(rr, "run_round_review", lambda s, kit, **kw: seen.update(kw) or Res())

    rc = ReaderContext(tool=ToolContext(session=cast(Session, object()), run_id=77), client=None)
    got = rt.review({**BRIEF, "_sources": {"word-table": "| cat |"}}, TEMPLATE, "haiku", None, rc)
    assert got["render_issues"] == render_issues
    assert got["not_looked"] == ["r2: no answer"]
    assert seen["author_run_id"] == "77"
    assert any("IMG_ZERO_SIZE" in n for n in seen["extra_notes"])
    assert any("Source `word-table`" in n for n in seen["extra_notes"])
    # the author's brief reaches the reviewer as context, not as its own task
    (asked,) = [n for n in seen["extra_notes"] if BRIEF["request"] in n]
    assert "change or save nothing" in asked

    ok, why = rt.review_passes(got)
    assert not ok
    assert why == ["render error: IMG_ZERO_SIZE (r1) 0x0 img"]
    assert rt.review_passes(
        {
            "completed": True,
            "findings": [{"severity": "major", "category": "words", "title": "alias", "round": "r1"}],
            "render_issues": [{"round": "r1", "severity": "warning", "code": "OVERLAP", "message": "tight"}],
        }
    ) == (True, [])
    assert rt.review_passes({"completed": False, "findings": []}) == (
        False,
        ["the reviewer did not finish, so there is no review"],
    )

    class Kit:
        rounds: ClassVar[list[dict[str, str]]] = [{"id": "r1"}]

    monkeypatch.setattr(rt, "make_kit", lambda b, a, out, shots: (out, []))
    monkeypatch.setattr(kitlib, "load", lambda folder: Kit())
    monkeypatch.setattr(kitlib, "render_blind", lambda kit, r, notes: "BLIND")
    monkeypatch.setattr(kitlib, "render_key", lambda r: "KEY")
    asked: list[str] = []
    monkeypatch.setattr(
        models, "ask", lambda prompt, app, **k: asked.append(prompt) or {"json": {"verdict": "pass", "problems": []}}
    )
    assert rt.sanity({**BRIEF, "_sources": {"word-table": "| cat |"}}, TEMPLATE, "m", None)["verdict"] == "pass"
    assert '"schema_version": 1' in asked[0]
    assert "SOURCE word-table:\n| cat |" in asked[0]
    assert rt.WORDS_FIXED in asked[0]
    rt.sanity({**BRIEF, "_sources": {}}, TEMPLATE, "m", None)
    assert rt.NO_WORD_TABLE in asked[1]
    assert rt.WORDS_FIXED not in asked[1]
    held = {"wording_clear": True, "nothing_given_away": True, "feedback_teaches": True, "safe_and_true": True}
    assert rt.sanity_passes({"verdict": "fail", "problems": ["note"], **held}) == (True, ["note"])
    assert rt.sanity_passes({"verdict": "fail", "problems": ["bad"], **{**held, "feedback_teaches": False}})[0] is False


def test_end_to_end_authoring_run_submits_draft_idempotently_and_replays(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    verify_report = {
        "ok": True,
        "mode": "draft",
        "template_id": "matching",
        "content_hash": "deadbeef12345678",
        "snapshots": {"curriculum_bundle": "s1"},
        "duration_ms": 10,
        "steps": [],
        "issues": [],
    }
    routes = {
        ("GET", "/api/v1/templates/capabilities"): (200, CAPS),
        ("POST", "/api/v1/templates/verify"): (200, verify_report),
        ("POST", "/api/v1/templates/matching/versions"): (
            201,
            {
                "version": {"template_id": "matching", "version": 4, "content_hash": "deadbeef12345678"},
                "report": verify_report,
            },
        ),
    }

    class ScriptedAuthor:
        def __init__(self) -> None:
            self.calls = [
                [llm.LlmToolCall(id="c1", name="write", arguments={"artifact": TEMPLATE})],
                [
                    llm.LlmToolCall(id="c2", name="review", arguments={}),
                    llm.LlmToolCall(id="c3", name="sanity", arguments={}),
                ],
                [
                    llm.LlmToolCall(
                        id="c4",
                        name="Complete",
                        arguments={
                            "status": "done",
                            "summary": "passed",
                            "criteria": [{"criterion": c, "status": "met", "evidence": "ok"} for c in rt.CRITERIA],
                        },
                    )
                ],
            ]

        def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
            return llm.LlmResponse(tool_calls=self.calls.pop(0))

        def submit_async(self, req: llm.LlmRequest) -> int:
            raise AssertionError("sync only")

        def poll_async(self, job_id: int) -> llm.LlmResponse | None:
            return None

    with _loopback_flashtap(routes) as (base, seen):
        res, passed = runner.run_authoring(
            db_session,
            rt.ROUND_TEMPLATE,
            {**BRIEF, "_flashtap_url": base, "note": "Phase 4B test draft"},
            models={"author": "a", "review": "r", "sanity": "s"},
            llm_client=ScriptedAuthor(),
            reader_fns={
                "review": lambda _b, _a, _m, _ap, _rc: {
                    "completed": True,
                    "summary": "clean",
                    "findings": [],
                    "solver_disagreed": [],
                    "render_issues": [],
                },
                "sanity": lambda _b, _a, _m, _ap: {"verdict": "pass", "problems": []},
            },
            root=tmp_path,
            max_turns=6,
            code_mode="off",
        )
        assert res.approved
        assert passed == TEMPLATE

        posts = [x for x in seen if x["path"] == "/api/v1/templates/matching/versions"]
        assert len(posts) == 1
        assert posts[0]["body"]["author"] == "strata-agent"
        assert posts[0]["body"]["author_run_id"] == str(res.authoring_run_id)
        assert posts[0]["body"]["note"] == "Phase 4B test draft"
        assert posts[0]["body"]["review_summary"]["review"]["summary"] == "clean"
        assert posts[0]["body"]["review_summary"]["sanity"]["verdict"] == "pass"

        choice = db_session.scalars(
            select(AuthoringChoice).where(AuthoringChoice.authoring_run_id == res.authoring_run_id)
        ).one()
        assert choice.adoption == "draft saved to flashtap: matching@4 (deadbeef1234)"

        # Idempotent retry of record_result does not submit a duplicate draft version
        run_row = db_session.get_one(AgentRun, res.run.id)
        rebuilt = runner.rebuild_session(
            run_row, engine.RunSpec.model_validate_json(run_row.spec_json), db_session, root=tmp_path
        )
        rt.record_result(db_session, rebuilt, run_row, tmp_path)
        assert len([x for x in seen if x["path"] == "/api/v1/templates/matching/versions"]) == 1

        # Also verify the run reads back through /authoring's saved view
        doc = saved.get_run(db_session, res.authoring_run_id)
        assert doc.kind == "round_template"
        assert "_flashtap_url" not in doc.brief
        assert "capabilities" in doc.source_names
        assert '"schema_version": 1' in doc.candidate_list[0].text
        assert db_session.scalars(select(Artifact).where(Artifact.kind == rt.SUBMISSION_ARTIFACT_KIND)).one()

        # Draft submission failure raises a clear RuntimeError
        monkeypatch.setattr(rt, "_flashtap_url", lambda _b: base)
    with (
        _loopback_flashtap(
            {
                ("POST", "/api/v1/templates/matching/versions"): (
                    400,
                    {"issues": [{"code": "SCHEMA_INVALID", "path": "/", "message": "bad"}]},
                )
            }
        ) as (bad_base, _),
        pytest.raises(RuntimeError, match="SCHEMA_INVALID"),
    ):
        rt.submit_draft(bad_base, "matching", TEMPLATE, author_run_id="9")


def test_author_cli_passes_flashtap_url_privately(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from strata_python.testing import run_cli

    from strataagent import cli, store

    brief_path = tmp_path / "brief.json"
    brief_path.write_text(json.dumps(BRIEF), encoding="utf-8")
    captured: dict[str, Any] = {}

    def fake_run(_s: Session, kind: Any, brief: dict[str, Any], **kw: Any) -> Any:
        captured["kind"] = kind.name
        captured["brief"] = dict(brief)
        captured["public"] = kind.public(brief)
        res = runner.AuthoringResult(
            run=store.get_run(
                db_session,
                engine.create_run(
                    db_session,
                    engine.RunSpec(
                        template_name="authoring.round_template",
                        system_prompt="s",
                        model="a",
                        priority="high",
                        initial_user_message="u",
                    ),
                ).id,
            ),
            authoring_run_id=1,
            kind="round_template",
            approved=True,
        )
        return res, TEMPLATE

    monkeypatch.setattr(runner, "run_authoring", fake_run)
    got = run_cli(
        cli.main,
        "author",
        "round_template",
        str(brief_path),
        "--flashtap-url",
        "http://127.0.0.1:8361",
    )
    assert got.code == 0, got.out
    assert captured["kind"] == "round_template"
    assert captured["brief"]["_flashtap_url"] == "http://127.0.0.1:8361"
    assert "_flashtap_url" not in captured["public"]


def test_record_result_uses_passed_candidate_readings_and_skips_when_unconfigured(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rt, "verify_template", lambda _b, _a, mode="draft": {"ok": True, "issues": []})
    run = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name="authoring.round_template",
            system_prompt="s",
            model="a",
            priority="high",
            initial_user_message="u",
        ),
    )
    sess = runner.new_session(rt.ROUND_TEMPLATE, BRIEF, {"author": "a", "review": "r", "sanity": "s"})
    assert rt.record_result(db_session, sess, run, tmp_path) is None  # no passing artifact
    sess.set_artifact(TEMPLATE)
    sess.record_reading("review", True, {"completed": True, "summary": "v1 clean", "findings": []})
    sess.record_reading("sanity", True, {"verdict": "pass", "problems": []})
    sess.passed = TEMPLATE
    sess.passed_version = 1
    assert rt.record_result(db_session, sess, run, tmp_path) is None  # no flashtap_url

    # A later edit clears sess.readings, but record_result still submits v1's readings from sess.candidates
    sess.set_artifact({**TEMPLATE, "title": "Edited v2"})
    assert sess.readings == {}
    verify_report = {"ok": True, "mode": "draft", "template_id": "matching", "issues": []}
    routes = {
        ("POST", "/api/v1/templates/matching/versions"): (
            201,
            {
                "version": {"template_id": "matching", "version": 5, "content_hash": "cafebabe0000"},
                "report": verify_report,
            },
        )
    }
    with _loopback_flashtap(routes) as (base, seen):
        sess.brief["_flashtap_url"] = base
        rec = rt.record_result(db_session, sess, run, tmp_path)
    assert rec is not None
    assert rec["version"] == 5
    assert seen[0]["body"]["review_summary"]["review"]["summary"] == "v1 clean"
    assert seen[0]["body"]["review_summary"]["sanity"]["verdict"] == "pass"


def test_http_and_server_and_sanity_error_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Unreachable HTTP server raises a clear RuntimeError
    with pytest.raises(RuntimeError, match="Could not reach Flashtap"):
        rt._http_json("GET", "http://127.0.0.1:1/api/v1/templates/capabilities", timeout=1)

    # Non-JSON and detail error extraction
    assert rt._extract_error_detail("plain boom") == "plain boom"
    assert rt._extract_error_detail("") == "empty error body"
    assert rt._extract_error_detail(json.dumps({"detail": "nope"})) == "nope"
    assert rt._extract_error_detail(json.dumps({"other": 1})) == '{"other": 1}'

    # Server stopped immediately and never answered
    class Dead:
        def poll(self) -> int | None:
            return 1

        def terminate(self) -> None:
            pass

        def wait(self, timeout: int) -> None:
            pass

        def kill(self) -> None:
            pass

    monkeypatch.setattr(rt.subprocess, "Popen", lambda *a, **k: Dead())
    monkeypatch.setattr(rt, "_flashtap_dir", lambda: tmp_path)
    with pytest.raises(RuntimeError, match="stopped at start"), rt._server(tmp_path):
        pass

    class Live(Dead):
        def poll(self) -> int | None:
            return None

    def refuse(url: str, timeout: int) -> None:
        raise OSError("refused")

    monkeypatch.setattr(rt.subprocess, "Popen", lambda *a, **k: Live())
    monkeypatch.setattr(rt.urllib.request, "urlopen", refuse)
    monkeypatch.setattr(rt.time, "sleep", lambda _s: None)
    with pytest.raises(RuntimeError, match="did not answer"), rt._server(tmp_path):
        pass

    # Sanity text extraction and invalid JSON rejection
    from strata_python.clients import models

    class Kit:
        rounds: ClassVar[list[dict[str, str]]] = [{"id": "r1"}]

    monkeypatch.setattr(rt, "make_kit", lambda b, a, out, shots: (out, []))
    monkeypatch.setattr(kitlib, "load", lambda folder: Kit())
    monkeypatch.setattr(kitlib, "render_blind", lambda kit, r, notes: "BLIND")
    monkeypatch.setattr(kitlib, "render_key", lambda r: "KEY")
    answers = [{"text": 'Result: {"verdict": "review", "problems": ["check"]}'}, {"text": "no json"}]
    monkeypatch.setattr(models, "ask", lambda prompt, app, **k: answers.pop(0))
    assert rt.sanity(BRIEF, TEMPLATE, "m", None)["problems"] == ["check"]
    with pytest.raises(RuntimeError, match="no verdict"):
        rt.sanity(BRIEF, TEMPLATE, "m", None)

    # An acp- group is not a strata-models id: the reading goes to the agent
    monkeypatch.setattr(clients, "ask_json", lambda prompt, model, schema: '{"verdict": "pass", "problems": []}')
    assert rt.sanity(BRIEF, TEMPLATE, "acp-small", None)["verdict"] == "pass"


def test_remaining_edge_cases_for_save_verify_and_render_checks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Non-JSON HTTP 200 response
    class RawHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"not-json")

        def log_message(self, format: str, *args: Any) -> None:
            del format, args

    raw_srv = HTTPServer(("127.0.0.1", 0), RawHandler)
    raw_thread = threading.Thread(target=raw_srv.serve_forever, daemon=True)
    raw_thread.start()
    try:
        with pytest.raises(RuntimeError, match="non-JSON"):
            rt._http_json("GET", f"http://127.0.0.1:{raw_srv.server_address[1]}/x")
    finally:
        raw_srv.shutdown()
        raw_srv.server_close()
        raw_thread.join(timeout=5)

    # Non-object verify payloads (HTTP and CLI) both become blocking `_raw_error` reports
    with _loopback_flashtap({("POST", "/api/v1/templates/verify"): (200, [1, 2])}) as (base, _):
        assert rt.verify_template({**BRIEF, "_flashtap_url": base}, TEMPLATE) == {
            "_raw_error": "Flashtap verify returned a non-object JSON payload."
        }
    monkeypatch.setattr(rt, "flashtap_cli", lambda *a, **k: _done("[]"))
    assert rt.verify_template(BRIEF, TEMPLATE) == {"_raw_error": "verification returned a non-object JSON payload"}

    # Missing sources.json after exit 0 returns just capabilities
    exe = tmp_path / ".venv" / "bin" / "flashtap"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(settings, "authoring_flashtap_dir", lambda: str(tmp_path))
    monkeypatch.setattr(
        rt,
        "flashtap_cli",
        lambda *a, **k: _done(json.dumps(CAPS)) if a[:2] == ("templates", "capabilities") else _done(),
    )
    assert [s.name for s in rt.kind_sources(BRIEF)] == ["generators", "capabilities", "schema"]

    # _save_to_throwaway_home return variants (note, empty stdout, non-JSON, flat int version, non-dict)
    tpl = tmp_path / "m.json"
    tpl.write_text("{}", encoding="utf-8")
    outs = ["", "oops", json.dumps({"version": 7}), json.dumps([])]
    monkeypatch.setattr(rt, "flashtap_cli", lambda *a, **k: _done(outs.pop(0)))
    assert rt._save_to_throwaway_home(tpl, tmp_path / "h1", note="n") is None
    assert rt._save_to_throwaway_home(tpl, tmp_path / "h2") is None
    assert rt._save_to_throwaway_home(tpl, tmp_path / "h3") == 7
    assert rt._save_to_throwaway_home(tpl, tmp_path / "h4") is None

    # Render-check parsing variants (`issues` dict, non-list/non-dict)
    assert rt._collect_render_list({"issues": [{"code": "CLIP", "message": "cut"}]})[0]["code"] == "CLIP"
    assert rt._collect_render_list("ignored") == []
    assert rt.format_issue({"stage": "schema", "code": "X", "path": "/id"}) == ("schema:X", "/id")
    assert rt.format_verification_issues({"ok": True, "issues": ["skip"]}, expected_id="matching") == []

    # submit_draft rejects non-object JSON
    with (
        _loopback_flashtap({("POST", "/api/v1/templates/matching/versions"): (200, [])}) as (base, _),
        pytest.raises(RuntimeError, match="non-object"),
    ):
        rt.submit_draft(base, "matching", TEMPLATE, author_run_id="1")

    # build_review_summary omits absent readers
    assert rt.build_review_summary({}) == {}


def test_review_fixes_env_removal_malformed_verify_render_checks_and_recovery(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from strataagent import worker
    from strataagent.models import AuthoringCandidate, AuthoringReading, AuthoringRun

    # 1. `_flashtap` preserves explicit env removals (FLASHTAP_SPEC_FILES must not leak back from os.environ)
    exe = tmp_path / ".venv" / "bin" / "flashtap"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(settings, "authoring_flashtap_dir", lambda: str(tmp_path))
    monkeypatch.setenv("FLASHTAP_SPEC_FILES", "/legacy.toml")
    captured_envs: list[dict[str, str]] = []

    def fake_subproc(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        captured_envs.append(dict(kw["env"]))
        return _done(json.dumps({"version": {"version": 1}}))

    monkeypatch.setattr(rt.subprocess, "run", fake_subproc)
    tpl_file = tmp_path / "m.json"
    tpl_file.write_text("{}", encoding="utf-8")
    rt._save_to_throwaway_home(tpl_file, tmp_path / "home")
    assert "FLASHTAP_SPEC_FILES" not in captured_envs[0]
    assert captured_envs[0]["FLASHTAP_HOME"] == str(tmp_path / "home")

    # 2. `prepare_session` pins both ambient FLASHTAP_URL and intentionally unconfigured `""`
    monkeypatch.setenv("FLASHTAP_URL", "http://127.0.0.1:9999/")
    s_env = runner.new_session(rt.ROUND_TEMPLATE, dict(BRIEF), {"author": "a", "review": "r", "sanity": "s"})
    rt.prepare_session(s_env, None)
    assert s_env.brief["_flashtap_url"] == "http://127.0.0.1:9999"
    monkeypatch.delenv("FLASHTAP_URL", raising=False)
    assert rt._flashtap_url(s_env.brief) == "http://127.0.0.1:9999"

    s_none = runner.new_session(rt.ROUND_TEMPLATE, dict(BRIEF), {"author": "a", "review": "r", "sanity": "s"})
    rt.prepare_session(s_none, None)
    assert s_none.brief["_flashtap_url"] == ""
    monkeypatch.setenv("FLASHTAP_URL", "http://127.0.0.1:8888")
    assert rt._flashtap_url(s_none.brief) is None  # pinned `""` ignores later ambient env

    # 3. Malformed verifier payloads (including HTTP 400 `{"detail": "..."}`) fail the gate
    assert rt.format_verification_issues({"detail": "bad request"}, expected_id="matching")[0][0] == "verify"
    assert rt.format_verification_issues({"ok": True}, expected_id="matching")[0][0] == "verify"
    with _loopback_flashtap({("POST", "/api/v1/templates/verify"): (400, {"detail": "boom"})}) as (bad_base, _):
        got = rt.code_checks({**BRIEF, "_flashtap_url": bad_base}, TEMPLATE)
    assert got == [("verify", "Flashtap HTTP 400: boom")]

    # 4. Corrupt or unrecognized render-checks.json / kit.json emits blocking RENDER_CHECKS_INVALID
    bad_kit = tmp_path / "bad_kit"
    bad_kit.mkdir()
    (bad_kit / "render-checks.json").write_text("{not json", encoding="utf-8")
    (bad_kit / "kit.json").write_text(
        json.dumps({"render_issues": "nope", "rounds": [{"id": "r1", "render_checks": 123}]}), encoding="utf-8"
    )
    issues = rt.load_render_checks(bad_kit)
    assert all(i["code"] == "RENDER_CHECKS_INVALID" and i["severity"] == "error" for i in issues)
    assert len(issues) == 3
    bad_kit2 = tmp_path / "bad_kit2"
    bad_kit2.mkdir()
    (bad_kit2 / "render-checks.json").write_text(json.dumps({"unexpected": True}), encoding="utf-8")
    (bad_kit2 / "kit.json").write_text("{broken", encoding="utf-8")
    assert len(rt.load_render_checks(bad_kit2)) == 2
    assert rt.review_passes({"completed": True, "findings": [], "render_issues": issues[:1]})[0] is False

    # 5. Recovery uses persisted AuthoringCandidate + full AuthoringReading, repairs missing adoption, and worker retries finalizing runs
    monkeypatch.delenv("FLASHTAP_URL", raising=False)
    verify_ok = {"ok": True, "mode": "draft", "template_id": "matching", "content_hash": "h1", "issues": []}
    routes = {
        ("GET", "/api/v1/templates/capabilities"): (200, CAPS),
        ("POST", "/api/v1/templates/verify"): (200, verify_ok),
        ("POST", "/api/v1/templates/matching/versions"): (
            201,
            {
                "version": {"template_id": "matching", "version": 8, "content_hash": "abcd1234567890"},
                "report": verify_ok,
            },
        ),
    }

    class Scripted:
        def __init__(self) -> None:
            self.turns = [
                [llm.LlmToolCall(id="c1", name="write", arguments={"artifact": TEMPLATE})],
                [
                    llm.LlmToolCall(id="c2", name="review", arguments={}),
                    llm.LlmToolCall(id="c3", name="sanity", arguments={}),
                ],
                [
                    llm.LlmToolCall(
                        id="c4",
                        name="Complete",
                        arguments={
                            "status": "done",
                            "summary": "ok",
                            "criteria": [{"criterion": c, "status": "met", "evidence": "ok"} for c in rt.CRITERIA],
                        },
                    )
                ],
            ]

        def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
            return llm.LlmResponse(tool_calls=self.turns.pop(0))

        def submit_async(self, req: llm.LlmRequest) -> int:
            raise AssertionError("sync only")

        def poll_async(self, job_id: int) -> llm.LlmResponse | None:
            return None

    with _loopback_flashtap(routes) as (base, seen):
        # First pass fails submission by simulating post-save finalizing row with empty adoption and cleared sess.passed
        monkeypatch.setattr(rt, "submit_draft", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("transient 503")))
        with pytest.raises(RuntimeError, match="transient 503"):
            runner.run_authoring(
                db_session,
                rt.ROUND_TEMPLATE,
                {**BRIEF, "_flashtap_url": base},
                models={"author": "a", "review": "r", "sanity": "s"},
                llm_client=Scripted(),
                reader_fns={
                    "review": lambda _b, _a, _m, _ap, _rc: {
                        "completed": True,
                        "summary": "full review summary",
                        "findings": [{"severity": "minor", "category": "words", "title": "m", "round": "r1"}],
                        "solver_disagreed": ["r1"],
                        "render_issues": [],
                    },
                    "sanity": lambda _b, _a, _m, _ap: {"verdict": "pass", "problems": ["p1"]},
                },
                root=tmp_path,
                max_turns=6,
                code_mode="off",
            )
        auth_run = db_session.scalars(select(AuthoringRun)).one()
        assert auth_run.status == runner.FINALIZING_STATUS
        assert db_session.get_one(AuthoringCandidate, auth_run.passed_candidate_id).artifact_json
        assert db_session.scalars(select(AuthoringReading)).all()

        # Restore submit_draft and let worker.tick() recover the standalone finalizing run (even with drifted verifier!)
        monkeypatch.undo()
        monkeypatch.setattr(settings, "authoring_flashtap_dir", lambda: str(tmp_path))
        monkeypatch.setattr(rt.subprocess, "run", fake_subproc)
        verify_drift = {
            "ok": False,
            "mode": "draft",
            "template_id": "matching",
            "issues": [{"code": "X", "severity": "error", "stage": "sweep", "path": "/", "message": "drifted"}],
        }
        drift_routes = {**routes, ("POST", "/api/v1/templates/verify"): (200, verify_drift)}
        with _loopback_flashtap(drift_routes) as (drift_base, drift_seen):
            # Repoint stored brief to drift_base so replay sees a drifted verifier verdict
            run_row = db_session.get_one(AgentRun, auth_run.run_id)
            spec_d = json.loads(run_row.spec_json)
            spec_d["context"]["brief"]["_flashtap_url"] = drift_base
            run_row.spec_json = json.dumps(spec_d)
            db_session.commit()

            worker.tick(db_session, artifact_root=tmp_path)

            posts = [x for x in drift_seen if x["path"] == "/api/v1/templates/matching/versions"]
            assert len(posts) == 1
            assert posts[0]["body"]["spec"] == TEMPLATE
            rev_sum = posts[0]["body"]["review_summary"]
            assert rev_sum["review"]["completed"] is True
            assert rev_sum["review"]["summary"] == "full review summary"
            assert rev_sum["review"]["findings"]["minor"] == 1
            assert rev_sum["review"]["solver_disagreed"] == ["r1"]
            assert rev_sum["sanity"] == {"verdict": "pass", "problems": ["p1"]}

            db_session.refresh(auth_run)
            assert auth_run.status == "done"
            choice = db_session.scalars(
                select(AuthoringChoice).where(AuthoringChoice.authoring_run_id == auth_run.id)
            ).one()
            assert choice.adoption == "draft saved to flashtap: matching@8 (abcd12345678)"

            # Repair missing adoption on existing receipt without posting again
            choice.adoption = ""
            db_session.commit()
            run_row = db_session.get_one(AgentRun, auth_run.run_id)
            rebuilt = runner.rebuild_session(
                run_row, engine.RunSpec.model_validate_json(run_row.spec_json), db_session, root=tmp_path
            )
            rt.record_result(db_session, rebuilt, run_row, tmp_path)
            db_session.refresh(choice)
            assert choice.adoption == "draft saved to flashtap: matching@8 (abcd12345678)"
            assert len([x for x in drift_seen if x["path"] == "/api/v1/templates/matching/versions"]) == 1
        assert len([x for x in seen if x["path"] == "/api/v1/templates/matching/versions"]) == 0

    # 6. Saved template-style round-review kit keeps legacy `mode`/`name` aliases for base-version readers
    kit_dir = tmp_path / "compat_kit"
    kit_dir.mkdir()
    doc = {"kit_version": 1, "guide": "G", "kind": {"id": "tpl", "title": "Tpl", "steps": []}, "rounds": []}
    from strataagent.roundreview import findings as fnd

    r2 = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name="round-review.review", system_prompt="s", model="m", priority="high", initial_user_message="u"
        ),
    )
    rr_saved.save(
        db_session,
        kitlib.Kit(root=kit_dir, doc=doc),
        fnd.RoundReport(summary="ok", findings=[]),
        run_id=r2.id,
        tried={},
        solves={},
        transcripts={},
        root=tmp_path,
    )
    kit_art = db_session.scalars(
        select(Artifact).where(Artifact.kind == "round-kit", Artifact.produced_by_run_id == r2.id)
    ).one()
    from strataagent import artifacts

    stored_doc = json.loads(artifacts.read_bytes(db_session, kit_art.sha256, root=tmp_path)[1])
    assert stored_doc["kind"]["mode"] == "tpl"
    assert stored_doc["kind"]["name"] == "Tpl"
    assert "mode" not in doc["kind"]  # caller's dict was not mutated


def test_backward_compatibility_with_legacy_round_spec_and_template_kits(db_session: Session, tmp_path: Path) -> None:
    # Legacy round_spec stays registered and readable alongside round_template
    assert "round_spec" in KINDS
    assert "round_template" in KINDS
    assert KINDS["round_spec"] is rs.ROUND_SPEC
    assert KINDS["round_template"] is rt.ROUND_TEMPLATE

    # roundreview reads template-style kit.json (`id`, `title`, `steps`) as well as legacy (`mode`, `name`, `levels`)
    kit_dir = tmp_path / "tpl_kit"
    (kit_dir / "shots").mkdir(parents=True)
    (kit_dir / "shots" / "r1.png").write_bytes(PNG)
    doc = {
        "kit_version": 1,
        "guide": "Guide",
        "kind": {
            "id": "matching",
            "title": "Matching",
            "steps": [{"label": "2 choices", "heard": True, "notes": ["step tip"]}],
        },
        "rounds": [
            {
                "id": "r1",
                "level": 0,
                "mechanic": "select_one",
                "blind": {
                    "prompt": "Where is the cat?",
                    "say": "Where is the cat?",
                    "options": [{"id": "o1", "picture": "cat", "word": "cat"}],
                },
                "key": {
                    "kind": "choose",
                    "answer": "o1",
                    "options": [{"id": "o1", "correct": True, "feedback": "Yes!", "distractor": "", "reveal": ""}],
                },
                "said": [{"line": "Where is the cat?", "before_answer": True, "clips": [], "seconds": None}],
                "shot": "shots/r1.png",
            }
        ],
    }
    (kit_dir / "kit.json").write_text(json.dumps(doc), encoding="utf-8")
    loaded = kitlib.load(kit_dir)
    assert kitlib.kind_id(loaded.kind) == "matching"
    assert kitlib.kind_name(loaded.kind) == "Matching"
    assert "Step 0: 2 choices" in kitlib.render_blind(loaded, loaded.rounds[0])
    assert "step tip" in kitlib.notes_block(loaded)

    from strataagent.roundreview import findings as fnd

    run = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name="round-review.review",
            system_prompt="s",
            model="m",
            priority="high",
            initial_user_message="u",
        ),
    )
    rr_saved.save(
        db_session,
        loaded,
        fnd.RoundReport(summary="looks good", findings=[]),
        run_id=run.id,
        tried={"r1": True},
        solves={},
        transcripts={},
        root=tmp_path,
    )
    rows = rr_saved.list_reviews(db_session, root=tmp_path)
    assert len(rows) == 1
    assert rows[0].kind == "matching"
    assert rows[0].name == "Matching"


def test_direct_db_pull_selector_provenance_and_render_report(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert rt.parse_revision_selector(None) is None
    assert rt.parse_revision_selector("") is None
    assert rt.parse_revision_selector("live") == "live"
    assert rt.parse_revision_selector("LATEST") == "latest"
    assert rt.parse_revision_selector(3) == 3
    assert rt.parse_revision_selector("4") == 4
    for bad in (True, 0, -2, "bogus"):
        with pytest.raises(ValueError, match="base_version"):
            rt.parse_revision_selector(bad)

    v1 = {
        "template_id": "matching",
        "version": 1,
        "content_hash": "h1",
        "author": "migration",
        "author_run_id": None,
        "review_summary": None,
        "spec": {**TEMPLATE, "title": "Matching v1"},
    }
    v2 = {**v1, "version": 2, "content_hash": "h2", "spec": {**TEMPLATE, "title": "Matching v2"}}
    v3 = {**v1, "version": 3, "content_hash": "h3", "spec": {**TEMPLATE, "title": "Matching v3"}}
    routes: dict[tuple[str, str], Any] = {
        ("GET", "/api/v1/templates/matching"): (
            200,
            {"id": "matching", "status": "live", "live_version": 2, "latest_version": 3, "live": v2, "latest": v3},
        ),
        ("GET", "/api/v1/templates/matching/versions"): (200, [v3, v2, v1]),
        ("GET", "/api/v1/templates/draft_only"): (
            200,
            {
                "id": "draft_only",
                "status": "draft",
                "live_version": None,
                "latest_version": 1,
                "live": None,
                "latest": v1,
            },
        ),
        ("GET", "/api/v1/templates/empty_tpl"): (
            200,
            {
                "id": "empty_tpl",
                "status": "draft",
                "live_version": None,
                "latest_version": 0,
                "live": None,
                "latest": None,
            },
        ),
    }
    with _loopback_flashtap(routes) as (base, seen):
        # Default prefers live over latest
        spec_def, prov_def = rt.fetch_template_revision(base, "matching") or ({}, {})
        assert spec_def["title"] == "Matching v2"
        assert prov_def["selector"] == "live"
        assert prov_def["version"] == 2
        assert prov_def["content_hash"] == "h2"
        assert prov_def["source_url"] == f"{base}/api/v1/templates/matching"

        # Explicit latest
        spec_lat, prov_lat = rt.fetch_template_revision(base, "matching", selector="latest") or ({}, {})
        assert spec_lat["title"] == "Matching v3"
        assert prov_lat["selector"] == "latest"

        # Explicit version matching live avoids /versions call; older version calls /versions
        before = len(seen)
        spec_v2, prov_v2 = rt.fetch_template_revision(base, "matching", selector=2) or ({}, {})
        assert spec_v2["title"] == "Matching v2"
        assert prov_v2["selector"] == "version:2"
        assert len(seen) == before + 1

        spec_v1, prov_v1 = rt.fetch_template_revision(base, "matching", selector=1) or ({}, {})
        assert spec_v1["title"] == "Matching v1"
        assert prov_v1["selector"] == "version:1"
        assert any(c["path"] == "/api/v1/templates/matching/versions" for c in seen)

        with pytest.raises(ValueError, match="not found"):
            rt.fetch_template_revision(base, "matching", selector=99)
        with pytest.raises(ValueError, match="no live version"):
            rt.fetch_template_revision(base, "draft_only", selector="live")
        with pytest.raises(ValueError, match="no revision"):
            rt.fetch_template_revision(base, "empty_tpl")

        # Missing template returns None only when allow_missing=True
        assert rt.fetch_template_revision(base, "brand_new", allow_missing=True) is None

        # prepare_brief pulls DB revision and records provenance without touching explicit base_template
        enriched = rt.prepare_brief({"template_id": "matching", "_flashtap_url": base, "base_version": "latest"})
        assert enriched["base_template"]["title"] == "Matching v3"
        assert enriched["starting_revision"]["version"] == 3
        explicit = {"template_id": "matching", "_flashtap_url": base, "base_template": TEMPLATE}
        assert rt.prepare_brief(explicit) is explicit

    # render-report.json parsing (valid, invalid JSON, missing rounds, bad issues list)
    rr_dir = tmp_path / "rr"
    rr_dir.mkdir()
    (rr_dir / "render-report.json").write_text(
        json.dumps(
            {
                "ok": False,
                "rounds": [{"id": "r1", "issues": [{"code": "SVG_ZERO_SIZE", "severity": "error", "message": "0x0"}]}],
            }
        ),
        encoding="utf-8",
    )
    assert rt.load_render_checks(rr_dir) == [
        {"round": "r1", "severity": "error", "code": "SVG_ZERO_SIZE", "message": "0x0"}
    ]
    (rr_dir / "render-report.json").write_text("{bad", encoding="utf-8")
    assert rt.load_render_checks(rr_dir)[0]["code"] == "RENDER_CHECKS_INVALID"
    (rr_dir / "render-report.json").write_text(json.dumps([]), encoding="utf-8")
    assert rt.load_render_checks(rr_dir)[0]["code"] == "RENDER_CHECKS_INVALID"
    (rr_dir / "render-report.json").write_text(json.dumps({"ok": True}), encoding="utf-8")
    assert rt.load_render_checks(rr_dir)[0]["code"] == "RENDER_CHECKS_INVALID"
    (rr_dir / "render-report.json").write_text(
        json.dumps({"ok": False, "rounds": [{"id": "r1", "issues": "nope"}]}), encoding="utf-8"
    )
    assert rt.load_render_checks(rr_dir)[0]["code"] == "RENDER_CHECKS_INVALID"
    (rr_dir / "render-report.json").write_text(json.dumps({"ok": False, "rounds": ["bad"]}), encoding="utf-8")
    assert rt.load_render_checks(rr_dir)[0]["code"] == "RENDER_CHECKS_INVALID"
    (rr_dir / "render-report.json").write_text(
        json.dumps({"ok": False, "rounds": [{"id": "r1", "issues": ["bad"]}]}), encoding="utf-8"
    )
    assert rt.load_render_checks(rr_dir)[0]["code"] == "RENDER_CHECKS_INVALID"

    # public_brief hides starting_revision.source_url while preserving version/hash provenance
    pub = rt.public_brief(
        {
            "template_id": "matching",
            "_flashtap_url": "http://127.0.0.1:8369",
            "starting_revision": {
                "version": 2,
                "content_hash": "h2",
                "source_url": "http://127.0.0.1:8369/api/v1/templates/matching",
            },
        }
    )
    assert "_flashtap_url" not in pub
    assert pub["starting_revision"] == {"version": 2, "content_hash": "h2"}

    # _capture_shots tolerates exit 1 when an older review-shots.mjs wrote issues, but raises if report is empty
    shot_dir = tmp_path / "shots"
    shot_dir.mkdir()
    (shot_dir / "render-report.json").write_text(
        json.dumps(
            {
                "ok": False,
                "rounds": [{"id": "r1", "issues": [{"code": "OVERLAP", "severity": "error", "message": "hit"}]}],
            }
        ),
        encoding="utf-8",
    )

    @contextmanager
    def fake_srv(_home: Path) -> Generator[str]:
        yield "http://127.0.0.1:9999"

    monkeypatch.setattr(rt, "_server", fake_srv)
    seen_argv: list[list[str]] = []
    monkeypatch.setattr(
        rt.subprocess,
        "run",
        lambda argv, **_k: seen_argv.append(list(argv)) or _done("", "render error", 1),
    )
    got_shots = rt._capture_shots(tmp_path / "home", shot_dir)
    assert seen_argv[0][-1] == "--warn-only"
    assert got_shots[0]["code"] == "OVERLAP"

    # Missing expected screenshot still raises on non-zero exit even when render-report.json has issues
    (shot_dir / "kit.json").write_text(json.dumps({"rounds": [{"id": "r1", "shot": "shots/r1.png"}]}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="screenshots could not be made"):
        rt._capture_shots(tmp_path / "home", shot_dir)
    (shot_dir / "shots").mkdir()
    (shot_dir / "shots" / "r1.png").write_bytes(PNG)
    assert rt._capture_shots(tmp_path / "home", shot_dir)[0]["code"] == "OVERLAP"

    (shot_dir / "render-report.json").write_text(
        json.dumps({"ok": True, "rounds": [{"id": "r1", "issues": []}]}), encoding="utf-8"
    )
    with pytest.raises(RuntimeError, match="screenshots could not be made"):
        rt._capture_shots(tmp_path / "home", shot_dir)


def test_throwaway_env_never_carries_the_database_settings(tmp_path: Path) -> None:
    environ = {
        "STRATA_DB_LIVE": "1",
        "STRATA_DB_DATABASE": "shared",
        "STRATA_DB_URL": "postgresql://example/db",
        "FLASHTAP_DATABASE_URL": "postgresql://example/db",
        "FLASHTAP_SPEC_FILES": "x.json",
        "PATH": "/usr/bin",
    }
    assert rt.throwaway_env(tmp_path, environ=environ) == {"PATH": "/usr/bin", "FLASHTAP_HOME": str(tmp_path)}


def test_kit_pages_ask_for_the_throwaway_version(tmp_path: Path) -> None:
    kit = tmp_path / "kit.json"
    kit.write_text(json.dumps({"rounds": [{"url": "review/round?template=a&version=7&seed=11&level=0"}]}))
    rt._point_kit_at_version(tmp_path, 1)  # pyright: ignore[reportPrivateUsage]
    assert json.loads(kit.read_text())["rounds"][0]["url"] == "review/round?template=a&version=1&seed=11&level=0"


def test_the_author_is_told_not_to_hide_a_problem() -> None:
    assert "Never get a pass by hiding a problem" in rt.SYSTEM_PROMPT
    assert "call `Complete` with status 'blocked', listing every stuck" in rt.SYSTEM_PROMPT


def test_preview_shows_the_drawn_rounds_and_needs_a_template(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    session: Any = type("S", (), {"artifact": None, "brief": BRIEF})()
    (tool,) = rt.preview_tools(session)
    ctx = ToolContext(session=db_session, run_id=0)
    assert tool.handler(ctx, {}).is_error
    session.artifact = TEMPLATE
    monkeypatch.setattr(rt, "preview_rounds", lambda b, a: "round one")
    assert tool.handler(ctx, {}).text == "round one"


def test_a_template_that_draws_from_overlays_gets_them_in_its_throwaway_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert not rt._uses_overlays(TEMPLATE)
    assert rt._uses_overlays({**TEMPLATE, "inputs": {"lesson": {"source": "overlay:spoken_lesson"}}})
    calls: list[tuple[str, ...]] = []

    def run(*args: str, **kw: Any) -> Any:
        calls.append(args)
        if args[1] == "export":
            Path(args[-1]).write_text(json.dumps({"templates": [{"id": "x"}], "overlays": [{"id": "o"}]}))
        else:
            assert json.loads(Path(args[2]).read_text()) == {"templates": [], "overlays": [{"id": "o"}]}
            assert kw["env"]["FLASHTAP_HOME"] == str(tmp_path / "home")
        return type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(rt, "flashtap_cli", run)
    rt._copy_overlays(tmp_path / "home")
    assert [c[1] for c in calls] == ["export", "import"]


def test_a_generator_change_request_names_the_generator_and_is_not_filed_twice(db_session: Session) -> None:
    session: Any = type("S", (), {"artifact": None, "sources": {"capabilities": json.dumps(CAPS)}, "state": {}})()
    _preview, binding, *_search = rt.author_tools(session)
    assert isinstance(binding, ToolBinding)
    assert binding.replay_recorded is not None
    assert binding.group == "preview"
    ctx = ToolContext(session=db_session, run_id=0)
    args = {"missing": "only three rounds", "change": "a `words` parameter", "evidence": "step 1"}
    assert binding.spec.handler(ctx, args).is_error  # nothing written yet
    session.artifact = TEMPLATE
    assert binding.spec.handler(ctx, {**args, "change": " "}).is_error
    assert not session.state
    assert not binding.spec.handler(ctx, args).is_error
    (report,) = db_session.scalars(select(ProblemReport)).all()
    assert (report.subject_name, report.priority) == ("generator:flashtap.pool_pick@1", "blocker")
    assert "names_mode" in report.evidence
    session.state = {}
    binding.replay_recorded(ctx, args, {})
    assert session.state == {"give_up_early": True}
    assert len(db_session.scalars(select(ProblemReport)).all()) == 1
    assert report.problem == "[fault] only three rounds"
    assert binding.spec.handler(ctx, {**args, "kind": "wish"}).is_error
    # The next run on this generator is told what has been asked, until it is closed.
    said = rt._open_requests(db_session, TEMPLATE)
    assert f"#{report.id} [fault] only three rounds" in said
    report.status = "resolved"
    assert rt._open_requests(db_session, TEMPLATE) == ""


def test_a_new_template_gets_a_live_example_and_a_generator_index(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = {"id": "shapes", "mechanics": {"interaction": "select_one"}}
    routes = {
        ("GET", "/api/v1/templates/capabilities"): (200, CAPS),
        ("GET", "/api/v1/templates"): (200, [{"id": "old", "status": "draft"}, {"id": "shapes", "status": "live"}]),
        ("GET", "/api/v1/templates/shapes"): (200, {"live": {"spec": spec}}),
    }
    monkeypatch.setattr(rt, "_flashtap_exe", lambda: Path(__file__))
    monkeypatch.setattr(rt, "flashtap_cli", lambda *a, **k: _done(code=1))
    with _loopback_flashtap(routes) as (base, _seen):
        got = rt.kind_sources({**BRIEF, "_flashtap_url": base})
    assert [s.name for s in got] == ["generators", "capabilities", "schema", "example"]
    assert "flashtap.pool_pick@1 |" in got[0].text
    assert json.loads(got[3].text) == spec


def test_a_flashtap_restart_is_waited_out(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    real = rt.urllib.request.urlopen

    def urlopen(req: Any, timeout: int) -> Any:
        calls.append(1)
        if len(calls) < 3:
            raise rt.urllib.error.URLError(ConnectionRefusedError())
        return real(req, timeout=timeout)

    monkeypatch.setattr(rt, "RESTART_WAITS", (0, 0, 0))
    monkeypatch.setattr(rt.urllib.request, "urlopen", urlopen)
    with _loopback_flashtap({("GET", "/x"): (200, {"ok": True})}) as (base, _seen):
        assert rt._http_json("GET", f"{base}/x")[1] == {"ok": True}
    assert len(calls) == 3


def test_templates_are_searched_by_meaning_and_read(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def spec(title: str) -> dict[str, Any]:
        return {"title": title, "description": "", "curriculum": {"skills": [{"skill": "a.b.c"}]}, "steps": []}

    embedded: list[str] = []

    def embed(texts: list[str]) -> Any:
        embedded.extend(texts)
        return np.array([[1.0, 0.0] if "coins" in t else [0.0, 1.0] for t in texts], dtype=np.float32)

    routes = {
        ("GET", "/api/v1/templates"): (
            200,
            [
                {"id": "money", "status": "live", "latest_version": 1},
                {"id": "cats", "status": "draft", "latest_version": 2},
                {"id": "gone", "status": "retired", "latest_version": 1},
            ],
        ),
        ("GET", "/api/v1/templates/money"): (200, {"latest": {"spec": spec("Count coins")}}),
        ("GET", "/api/v1/templates/cats"): (200, {"latest": {"spec": spec("Find the cat")}}),
    }
    monkeypatch.setattr(templatesearch, "embedder", lambda: embed)
    monkeypatch.setattr(templatesearch, "cache_path", lambda: tmp_path / "vectors.json")
    with _loopback_flashtap(routes) as (base, _seen):
        session: Any = type("S", (), {"brief": {**BRIEF, "_flashtap_url": base}})()
        find, read = rt.template_tools(session)
        ctx: Any = None
        first = find.handler(ctx, {"query": "adding coins"}).text
        find.handler(ctx, {"query": "adding coins"})
        shown = read.handler(ctx, {"id": "cats"}).text
    assert first.index("`money`") < first.index("`cats`")
    assert "gone" not in first
    assert sum("Count coins" in t for t in embedded) == 1  # cached
    assert json.loads(shown)["title"] == "Find the cat"


def test_picture_names_are_a_source_when_flashtap_lists_them() -> None:
    reply = {("GET", "/api/v1/templates/pictures"): (200, {"pictures": ["cat", "kite"]})}
    with _loopback_flashtap(reply) as (base, _seen):
        got = rt._picture_names({"flashtap_url": base})
    assert got is not None
    assert (got.name, got.text) == ("pictures", "cat\nkite")
    with _loopback_flashtap({}) as (base, _seen):
        assert rt._picture_names({"flashtap_url": base}) is None


def test_an_edit_may_quote_the_json_compactly_but_not_ambiguously() -> None:
    art = {"id": "t", "steps": [{"choices": 2, "label": "a b"}, {"choices": 3, "label": "c"}]}
    out, errs = rt.apply_patch(
        {}, art, {"changes": [{"before": '"choices":2,"label":"a b"', "after": '"choices": 4, "label": "z"'}]}
    )
    assert errs == []
    assert out["steps"][0] == {"choices": 4, "label": "z"}
    for before in ('"choices"', '"label":"a', '"missing":1', ""):
        assert rt.apply_patch({}, art, {"changes": [{"before": before, "after": "x"}]})[1]


def test_a_failed_edit_shows_where_it_was_aiming() -> None:
    art = {"id": "t", "steps": [{"choices": 2, "label": "a b"}, {"choices": 2, "label": "c"}]}
    _, errs = rt.apply_patch({}, art, {"changes": [{"before": '"label":"a b","choices":2', "after": "x"}]})
    assert "Keys are sorted" in errs[0]
    assert '"label": "a b"' in errs[0]
    _, errs = rt.apply_patch({}, art, {"changes": [{"before": '"choices":2', "after": "x"}]})
    assert "found 2" in errs[0]
    assert "unique" in errs[0]
    _, errs = rt.apply_patch({}, art, {"changes": [{"before": '"nothing"', "after": "x"}]})
    assert "none of its strings" in errs[0]


def test_an_edit_never_cuts_a_number_and_hints_quote_the_stored_text() -> None:
    art = {"id": "t", "choices": 25}
    for before in ('"choices":2', '"choices": 2', "5"):
        assert rt.apply_patch({}, art, {"changes": [{"before": before, "after": "x"}]})[1]
    changes = [{"before": '"t"', "after": '"changed"'}, {"before": '"id":"zz"', "after": "x"}]
    _, errs = rt.apply_patch({}, art, {"changes": changes})
    assert "changed" not in errs[0]


def test_a_throwaway_home_gets_the_word_lists_the_kit_was_made_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source"
    (source / "wordlists").mkdir(parents=True)
    (source / "wordlists" / "words.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("FLASHTAP_HOME", str(source))

    rt._copy_wordlists(tmp_path / "home")

    assert (tmp_path / "home" / "wordlists" / "words.json").read_text(encoding="utf-8") == "{}"

    monkeypatch.setenv("FLASHTAP_HOME", str(tmp_path / "none"))
    rt._copy_wordlists(tmp_path / "other")
    assert not (tmp_path / "other").exists()


def test_make_kit_gives_the_screenshot_home_the_word_lists_before_it_saves(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "source"
    (source / "wordlists").mkdir(parents=True)
    (source / "wordlists" / "words.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("FLASHTAP_HOME", str(source))
    held: list[bool] = []

    def save(path: Path, home: Path, **kw: Any) -> int:
        held.append((home / "wordlists" / "words.json").is_file())
        return 1

    monkeypatch.setattr(
        rt, "flashtap_cli", lambda *a, **k: type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()
    )
    monkeypatch.setattr(rt, "_save_to_throwaway_home", save)
    monkeypatch.setattr(rt, "_capture_shots", lambda home, kit_dir: [])

    rt.make_kit({"template_id": "shapes"}, TEMPLATE, tmp_path / "out", shots=True)

    assert held == [True]
