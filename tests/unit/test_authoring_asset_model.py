"""The `asset_model` kind: the program it takes, the sandbox each run draws, and what the author is shown.

The tests that run programs use the real kit in this checkout; for eryx, `STRATA_MODEL_KIT_SITE` names a folder made by
`wheels/site.py`. CI sets it."""

import ast
import base64
import json
import os
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from strata_python.model3d import gltf

from strataagent import settings
from strataagent.authoring.kind import KINDS
from strataagent.authoring.kinds import asset_model as am

PARITY = (Path(__file__).parent.parent / "data" / "asset_model_parity.py").read_text("utf-8")
KIT = Path(__file__).resolve().parents[2]
SITE = os.environ.get("STRATA_MODEL_KIT_SITE", "")
needs_site = pytest.mark.skipif(not SITE, reason="needs STRATA_MODEL_KIT_SITE, a folder made by wheels/site.py")


@pytest.fixture
def kit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "model_kit_dir", lambda: "")
    monkeypatch.setattr(settings, "model_site_dir", lambda: SITE)


def run(engine: str, code: str) -> tuple[list[tuple[str, str]], dict[str, object]]:
    brief = {"_sandbox": engine}
    return am.code_checks(brief, {"code": code}), am.build(brief, {"code": code})[0]


def test_the_kind_is_registered_and_defaults_to_our_agent_over_acp():
    kind = KINDS["asset_model"]
    assert kind.default_models() == {"author": "claude-code/sonnet"}
    assert kind.prepare_brief is am.prepare_brief
    assert "USDCraft" in (am.__doc__ or "")


def test_a_program_is_patched_by_exact_text():
    art = {"code": "a = 1\nb = 1\n"}
    assert am.apply_patch({}, art, {"edits": [{"old": "a = 1", "new": "a = 2"}]}) == ({"code": "a = 2\nb = 1\n"}, [])
    for bad in ({}, {"edits": [{"old": "= 1", "new": ""}]}, {"edits": [{"old": "c", "new": ""}]}, {"edits": ["x"]}):
        same, errs = am.apply_patch({}, art, bad)
        assert same == art
        assert errs
    assert am.shape_problems({"code": " "})
    assert am.shape_problems({"code": "x" * (am.MAX_CODE + 1)})
    assert am.shape_problems({"code": "x"}) == []


def test_a_folder_without_a_kit_says_how_to_set_it_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "model_kit_dir", lambda: "")
    assert am.kit_dir() == KIT  # the checkout it runs from
    monkeypatch.setattr(settings, "model_kit_dir", lambda: str(tmp_path))
    with pytest.raises(ValueError, match="uv sync"):
        am.kit_dir()


def test_runs_are_split_evenly_between_the_sandboxes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / "modelkit").mkdir()
    monkeypatch.setattr(settings, "model_site_dir", lambda: str(tmp_path))
    drawn = Counter(am.prepare_brief({"name": "x"})["_sandbox"] for _ in range(400))
    assert set(drawn) == {"monty", "eryx"}
    assert min(drawn.values()) > 130
    assert am.prepare_brief({"_sandbox": "eryx"})["_sandbox"] == "eryx"
    with pytest.raises(ValueError, match="monty or eryx"):
        am.prepare_brief({"_sandbox": "bash"})
    assert am.engine_of({}) == "monty"


def test_eryx_without_its_kit_folder_says_so_before_the_run(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "model_site_dir", lambda: "")
    with pytest.raises(ValueError, match="model_site_dir"):
        am.prepare_brief({"_sandbox": "eryx"})


def test_the_setting_takes_only_the_two_sandboxes():
    spec = settings.SETTINGS
    assert spec.get("model_sandbox") == "monty|eryx"
    with pytest.raises(ValueError, match="model_sandbox"):
        settings._model_sandbox("monty|bwrap")  # pyright: ignore[reportPrivateUsage]
    assert settings._model_sandbox(" eryx ") == "eryx"  # pyright: ignore[reportPrivateUsage]


def test_the_parity_program_calls_everything_the_kit_offers():
    module = ast.parse((KIT / "modelkit" / "__init__.py").read_text("utf-8"))
    names = next(
        ast.literal_eval(n.value)
        for n in module.body
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "__all__"
    )
    used = {n.id for n in ast.walk(ast.parse(PARITY)) if isinstance(n, ast.Name)}
    assert set(names) - used - {"Tests", "Part"} == set()  # the two a program is handed rather than imports


@needs_site
def test_both_sandboxes_build_the_same_model(kit: None):
    faults = [("test", "this one fails: on purpose")]
    monty, eryx = run("monty", PARITY), run("eryx", PARITY)
    assert monty[0] == faults
    assert eryx == monty
    assert am.render({"_sandbox": "monty"}, {"code": PARITY}) == am.render({"_sandbox": "eryx"}, {"code": PARITY})
    assert next(s.name for s in am.sources({})) == "kit.md"


HOSTILE = [
    "import os",
    "import numpy",
    "open('/etc/passwd').read()",
    "from modelkit import box\nbox((1, 1, 1)).export('/tmp/strata-escape.stl')",
    "while True: pass",
]


@pytest.mark.parametrize("program", HOSTILE[:4])
def test_a_monty_program_reaches_only_what_it_is_offered(kit: None, program: str):
    faults, report = run("monty", program + "\ndef build(): pass\n")
    assert faults
    assert faults[0][0] == "model"
    assert not report.get("facts")
    assert not Path("/tmp/strata-escape.stl").exists()


@needs_site
def test_an_eryx_program_has_no_host(kit: None):
    code = "import pathlib\nraise RuntimeError(str(pathlib.Path('/etc/passwd').exists()))\ndef build(): pass\n"
    assert "False" in run("eryx", code)[0][0][1]


def test_a_program_that_never_ends_is_stopped(kit: None, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(am, "TIMEOUT_S", 15)
    before = _in_scratch()
    assert "longer than 15 s" in run("monty", "def build():\n    while True: pass\n")[0][0][1]
    with pytest.raises(ValueError, match="no model"):
        am.render({"_sandbox": "monty"}, {"code": "def build(): pass\n"})
    time.sleep(0.5)  # a killed process takes a moment to go
    assert not _in_scratch() - before


def _in_scratch() -> set[str]:
    """Processes still working in a model's scratch folder (Linux; elsewhere there is nothing to read)."""
    found: set[str] = set()
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if "strata-model-" in os.readlink(proc / "cwd"):
                found.add(proc.name)
        except OSError:
            pass
    return found


def test_a_passing_run_is_filed_in_etch_with_its_program(
    kit: None, monkeypatch: pytest.MonkeyPatch, http_server: Any
) -> None:
    code = sorted((KIT / "modelkit" / "examples").glob("*.py"))[0].read_text("utf-8")
    http_server.route("POST", "/api/v1/models", {"id": 5})
    monkeypatch.setattr(settings, "etch_url", lambda: http_server.url)
    sess = SimpleNamespace(
        passed={"code": code}, brief={"_sandbox": "monty", "name": "Letter  Box"}, models={"author": "m"}
    )
    am.record_result(None, cast(Any, sess), SimpleNamespace(id=7), None)
    sent = json.loads(http_server.requests[-1].body)
    assert (sent["name"], sent["key"], sent["category"]) == ("letter box", "run-7", "object")
    doc, _ = gltf.split_glb(base64.b64decode(sent["glb"]))
    assert doc["asset"]["extras"]["strata"] == {"program": code, "run": 7}
    sess.passed = None
    am.record_result(None, cast(Any, sess), SimpleNamespace(id=8), None)
    assert len(http_server.requests) == 1
