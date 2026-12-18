"""The Round spec kind's parts that do not need a Flashtap checkout: patches, the verdict rules, the sweep's answer, the
kit and screenshot steps with the subprocesses doubled."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from strataagent import settings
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


def test_a_sanity_verdict_passes_only_on_pass():
    assert rs.sanity_passes({"verdict": "pass", "problems": []}) == (True, [])
    assert rs.sanity_passes({"verdict": "review", "problems": ["odd word"]}) == (False, ["odd word"])


def test_default_models_are_three_and_the_reader_models_differ_from_the_author():
    m = rs.default_models()
    assert set(m) == {"author", "review", "sanity"}
    assert len(set(m.values())) == 3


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
