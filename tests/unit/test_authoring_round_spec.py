"""The Round spec kind's parts that do not need a Flashtap checkout: patches, the verdict rules, the sweep's answer, the
kit and screenshot steps with the subprocesses doubled."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from strataagent import clients, settings
from strataagent.authoring.kinds import round_spec as rs

BRIEF = {"mode": "matching", "request": "Ask 'Where is the ...?'"}
TOML = 'mode = "matching"\nprompt = "Find the {word}."\n'


def _done(out: str = "", err: str = "", code: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, out, err)


def test_the_artifact_is_the_whole_file_and_a_patch_is_exact_replacement():
    assert rs.shape_problems({"toml": TOML}) == []
    assert rs.shape_problems({"toml": " "}) == ["the spec file is empty"]
    assert "object" in rs.shape_problems("nope")[0]
    assert rs.shape_problems({"toml": 3})
    art = {"toml": TOML}
    new, errs = rs.apply_patch(BRIEF, art, {"changes": [{"before": "Find the", "after": "Where is the"}]})
    assert errs == []
    assert new == {"toml": TOML.replace("Find the", "Where is the")}
    same, errs = rs.apply_patch(
        BRIEF, art, {"changes": [{"before": "nowhere", "after": "x"}, {"before": "", "after": "x"}]}
    )
    assert same is art
    assert len(errs) == 2
    assert rs.apply_patch(BRIEF, art, {})[1] == ["give at least one change"]
    assert rs.apply_patch(BRIEF, art, {"changes": [{"before": '"', "after": "'"}]})[1]  # more than one place


def test_the_sweep_answer_becomes_code_problems(monkeypatch: pytest.MonkeyPatch):
    seen: list[tuple[str, ...]] = []

    def fake(*args: str, **_k: Any):
        seen.append(args)
        return _done(
            json.dumps(
                {
                    "mode": "matching",
                    "ok": False,
                    "problems": ["step 0: a tile has no feedback line in 3 of 300 rounds"],
                }
            ),
            code=1,
        )

    monkeypatch.setattr(rs, "_flashtap", fake)
    got = rs.code_checks(BRIEF, {"toml": TOML})
    assert got == [("sweep", "step 0: a tile has no feedback line in 3 of 300 rounds")]
    assert seen[0][:3] == ("kinds", "check", "--spec")
    monkeypatch.setattr(
        rs, "_flashtap", lambda *a, **k: _done(json.dumps({"mode": "colours", "ok": True, "problems": []}))
    )
    assert rs.code_checks(BRIEF, {"toml": TOML})[0][0] == "mode"
    monkeypatch.setattr(rs, "_flashtap", lambda *a, **k: _done("not json", "Traceback ... boom"))
    assert rs.code_checks(BRIEF, {"toml": TOML}) == [("sweep", "Traceback ... boom")]


def test_a_missing_flashtap_checkout_is_said_plainly(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr(settings, "authoring_flashtap_dir", lambda: str(tmp_path))
    with pytest.raises(RuntimeError, match="authoring_flashtap_dir"):
        rs._flashtap("kinds", "check")


def test_a_review_passes_only_when_it_finished_and_has_no_blocker_or_major_finding():
    ok, why = rs.review_passes({"completed": True, "findings": [{"severity": "minor", "title": "t", "round": "r1"}]})
    assert ok
    assert why == []
    ok, why = rs.review_passes(
        {
            "completed": True,
            "findings": [{"severity": "major", "title": "Gives away", "round": "r2", "suggestion": "reword"}],
        }
    )
    assert not ok
    assert why == ["major: Gives away (r2) reword"]
    assert rs.review_passes({"completed": False, "findings": []}) == (
        False,
        ["the reviewer did not finish, so there is no review"],
    )


def test_a_sanity_reading_passes_when_the_four_answers_hold_whatever_else_it_doubts():
    held = {"wording_clear": True, "nothing_given_away": True, "feedback_teaches": True, "safe_and_true": True}
    assert rs.sanity_passes({"verdict": "pass", "problems": []}) == (True, [])
    assert rs.sanity_passes({"verdict": "fail", "problems": ["a van is a minibus"], **held}) == (
        True,
        ["a van is a minibus"],
    )
    assert rs.sanity_passes({"verdict": "review", "problems": ["x"], **held, "nothing_given_away": False})[0] is False
    assert rs.sanity_passes({"verdict": "fail", "problems": ["x"], **held, "wording_clear": False})[0] is False


def test_a_finding_about_the_pool_or_the_shared_template_is_advisory_and_does_not_fail_the_review():
    f = {"severity": "major", "title": "t", "round": "r"}
    assert rs.review_passes({"completed": True, "findings": [{**f, "category": "speech"}]}) == (True, [])
    assert rs.review_passes({"completed": True, "findings": [{**f, "category": "gives_away"}]})[0] is False


def test_the_kind_refuses_to_be_given_up_on_before_three_versions():
    assert rs.ROUND_SPEC.min_versions_before_giving_up == 3


def test_default_models_name_the_author_and_both_readers():
    m = rs.default_models()
    assert set(m) == {"author", "review", "sanity"}


def test_the_kit_is_made_with_flashtap_and_its_screenshots_from_a_server_that_draws_the_candidate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    calls: list[Any] = []
    monkeypatch.setattr(rs, "_flashtap", lambda *a, **k: calls.append(a) or _done())

    class Srv:
        def __enter__(self):
            return "http://127.0.0.1:1"

        def __exit__(self, *a: Any):
            return False

    servers: list[Path] = []
    monkeypatch.setattr(rs, "_server", lambda spec, home: servers.append(spec) or Srv())
    monkeypatch.setattr(rs.subprocess, "run", lambda argv, **k: calls.append(argv) or _done())
    folder = rs.make_kit(BRIEF, {"toml": TOML}, tmp_path, shots=True)
    assert folder == tmp_path / "matching"
    assert calls[0][:3] == ("kinds", "kit", "--spec")
    assert calls[1][:2] == ["node", "scripts/review-shots.mjs"]
    assert servers[0].name == "matching.toml"
    monkeypatch.setattr(rs.subprocess, "run", lambda argv, **k: _done("", "no chromium", 1))
    with pytest.raises(RuntimeError, match="screenshots"):
        rs.make_kit(BRIEF, {"toml": TOML}, tmp_path, shots=True)
    monkeypatch.setattr(rs, "_flashtap", lambda *a, **k: _done("", "bad mode", 2))
    with pytest.raises(RuntimeError, match="kit could not be made"):
        rs.make_kit(BRIEF, {"toml": TOML}, tmp_path, shots=False)


def test_a_throwaway_server_is_started_with_the_candidate_waited_for_and_stopped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    started: list[Any] = []

    class Proc:
        returncode: int | None = None

        def poll(self):
            return self.returncode

        def terminate(self):
            started.append("terminated")

        def wait(self, timeout: int):
            started.append("waited")

        def kill(self):
            started.append("killed")

    def popen(argv: list[str], env: dict[str, str], **_k: Any):
        started.append((argv[1], env["FLASHTAP_SPEC_FILES"], env["FLASHTAP_HOME"]))
        return Proc()

    class Ok:
        def __enter__(self):
            return self

        def __exit__(self, *a: Any):
            return False

    monkeypatch.setattr(rs.subprocess, "Popen", popen)
    monkeypatch.setattr(rs.urllib.request, "urlopen", lambda url, timeout: Ok())
    monkeypatch.setattr(rs, "_flashtap_dir", lambda: tmp_path)
    spec = tmp_path / "matching.toml"
    with rs._server(spec, tmp_path / "home") as base:
        assert base.startswith("http://127.0.0.1:")
    assert started[0] == ("serve", str(spec), str(tmp_path / "home"))
    assert started[-3:] == ["terminated", "waited", "killed"]  # it never exits on its own in this double


def test_a_server_that_stops_or_never_answers_is_an_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    class Dead:
        def poll(self):
            return 1

        def terminate(self):
            pass

        def wait(self, timeout: int):
            pass

        def kill(self):
            pass

    monkeypatch.setattr(rs.subprocess, "Popen", lambda *a, **k: Dead())
    monkeypatch.setattr(rs, "_flashtap_dir", lambda: tmp_path)
    with pytest.raises(RuntimeError, match="stopped at start"), rs._server(tmp_path / "m.toml", tmp_path):
        pass

    class Live(Dead):
        def poll(self):
            return None

    def refuse(url: str, timeout: int):
        raise OSError("refused")

    monkeypatch.setattr(rs.subprocess, "Popen", lambda *a, **k: Live())
    monkeypatch.setattr(rs.urllib.request, "urlopen", refuse)
    monkeypatch.setattr(rs.time, "sleep", lambda _s: None)
    with pytest.raises(RuntimeError, match="did not answer"), rs._server(tmp_path / "m.toml", tmp_path):
        pass


def test_the_review_reader_runs_the_round_review_on_a_kit_of_the_candidate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    from contextlib import contextmanager

    from strataagent import db
    from strataagent.roundreview import harness as rr

    seen: dict[str, Any] = {}

    class Res:
        summary = "ok"
        findings: ClassVar[list[Any]] = []
        solver_disagreed: ClassVar[list[str]] = ["r1"]
        not_looked: ClassVar[list[str]] = ["r2: no answer"]
        run: ClassVar[Any] = SimpleNamespace(id=41)
        notes: ClassVar[list[str]] = []

    @contextmanager
    def fake_session():
        yield object()

    monkeypatch.setattr(db, "session", fake_session)
    monkeypatch.setattr(rs, "make_kit", lambda b, a, out, shots: seen.update(shots=shots) or out / "matching")
    monkeypatch.setattr(rr, "run_round_review", lambda s, kit, **kw: seen.update(kw) or Res())
    got = rs.review(BRIEF, {"toml": TOML}, "claude-haiku-5-5-api", None)
    assert got == {
        "completed": True,
        "reader_run": 41,
        "summary": "ok",
        "findings": [],
        "solver_disagreed": ["r1"],
        "notes": [],
        "not_looked": ["r2: no answer"],
    }
    assert seen["shots"] is True
    assert seen["model"] == "claude-haiku-5-5-api"
    (note,) = seen["extra_notes"]  # the brief, framed as context: the reviewer changes nothing
    assert BRIEF["request"] in note
    assert "change or save nothing" in note


def test_the_sanity_reader_asks_a_model_about_sample_rounds_and_parses_its_verdict(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    from strata_python.clients import models

    from strataagent.roundreview import kit as kitlib

    class Kit:
        rounds: ClassVar[list[dict[str, str]]] = [{"id": "r1"}, {"id": "r2"}]

    monkeypatch.setattr(rs, "make_kit", lambda b, a, out, shots: out)
    monkeypatch.setattr(kitlib, "load", lambda folder: Kit())
    monkeypatch.setattr(kitlib, "render_blind", lambda kit, r, notes: f"BLIND {r['id']}")
    monkeypatch.setattr(kitlib, "render_key", lambda r: f"KEY {r['id']}")
    asked: list[str] = []
    answers: list[dict[str, Any]] = [
        {"json": {"verdict": "pass", "problems": []}},
        {"text": 'Here: {"verdict": "review", "problems": ["odd"]}'},
        {"text": "no json here"},
    ]
    monkeypatch.setattr(models, "ask", lambda prompt, app, **k: asked.append(prompt) or answers.pop(0))
    assert rs.sanity(BRIEF, {"toml": TOML}, "m", None)["verdict"] == "pass"
    assert "BLIND r1" in asked[0]
    assert "KEY r2" in asked[0]
    assert rs.sanity(BRIEF, {"toml": TOML}, "m", None)["problems"] == ["odd"]
    with pytest.raises(RuntimeError, match="no verdict"):
        rs.sanity(BRIEF, {"toml": TOML}, "m", None)
    # An acp- group is not a strata-models id: the reading goes to the agent
    monkeypatch.setattr(clients, "ask_json", lambda prompt, model, schema: '{"verdict": "pass", "problems": []}')
    assert rs.sanity(BRIEF, {"toml": TOML}, "acp-small", None)["verdict"] == "pass"


def test_the_kinds_sources_come_from_flashtap_and_the_readers_get_them(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    from strata_python.clients import models

    from strataagent.roundreview import kit as kitlib

    def fake(*args: str, **_k: Any) -> subprocess.CompletedProcess[str]:
        out = Path(args[args.index("--out") + 1])
        (out / "sources.json").write_text(
            json.dumps(
                [
                    {"name": "kind-dossier", "why": "w1", "media_type": "application/json", "text": "{}"},
                    {"name": "word-table", "why": "w2", "media_type": "text/markdown", "text": "| cat |"},
                ]
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(rs, "_flashtap", fake)
    got = rs.kind_sources(BRIEF)
    assert [(s.name, s.why, s.provenance["repo"]) for s in got] == [
        ("kind-dossier", "w1", "flashtap"),
        ("word-table", "w2", "flashtap"),
    ]
    assert [r.sources for r in rs.ROUND_SPEC.readers] == [("word-table",), ("kind-dossier", "word-table")]
    monkeypatch.setattr(rs, "_flashtap", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "no such kind"))
    with pytest.raises(RuntimeError, match="no such kind"):
        rs.kind_sources(BRIEF)

    class Kit:
        rounds: ClassVar[list[dict[str, str]]] = [{"id": "r1"}]

    monkeypatch.setattr(rs, "make_kit", lambda b, a, out, shots: out)
    monkeypatch.setattr(kitlib, "load", lambda folder: Kit())
    monkeypatch.setattr(kitlib, "render_blind", lambda kit, r, notes: "BLIND")
    monkeypatch.setattr(kitlib, "render_key", lambda r: "KEY")
    asked: list[str] = []
    monkeypatch.setattr(
        models, "ask", lambda prompt, app, **k: asked.append(prompt) or {"json": {"verdict": "pass", "problems": []}}
    )
    rs.sanity({**BRIEF, "_sources": {"word-table": "| cat | animals |"}}, {"toml": TOML}, "m", None)
    assert "SOURCE word-table:\n| cat | animals |" in asked[0]


def test_a_major_words_finding_does_not_fail_the_gate() -> None:
    from strataagent.authoring.kinds import round_spec

    assert "words" in round_spec.ADVISORY_CATEGORIES
