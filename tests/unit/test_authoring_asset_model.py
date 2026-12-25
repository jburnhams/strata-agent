"""The `asset_model` kind: the program it takes, the sandbox it is built in, and what the author is shown. The kit
itself is strata-threedee's, so a small stand-in with its command line takes its place here."""

import json
import sys
from pathlib import Path

import pytest

from strataagent import settings
from strataagent.authoring.kind import KINDS
from strataagent.authoring.kinds import asset_model as am

# The kit's contract: `python -m modelkit model.py --out out [--views json]` writes report.json and look.png.
STANDIN = """
import json, pathlib, sys
source, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[3])
out.mkdir()
code = source.read_text()
if "crash" in code:
    sys.exit("boom")
exec_problems = ["a part floats"] if "float" in code else []
report = {"problems": exec_problems, "failed_tests": ["the lid lifts"] if "stuck" in code else [],
          "facts": {"views": sys.argv[5] if len(sys.argv) > 5 else "",
                    "secret": pathlib.Path("/home").exists() and any(pathlib.Path("/home").iterdir())}}
(out / "report.json").write_text(json.dumps(report))
if "nopicture" not in code:
    (out / "look.png").write_bytes(b"\\x89PNG stand-in")
"""

linux = pytest.mark.skipif(sys.platform != "linux", reason="the program only runs inside bubblewrap, a Linux tool")


@pytest.fixture
def kit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "kit"
    for sub in ("modelkit/examples", "src", ".venv/bin"):
        (folder / sub).mkdir(parents=True)
    (folder / "modelkit" / "__main__.py").write_text(STANDIN)
    (folder / "modelkit" / "README.md").write_text("# The model kit")
    (folder / "modelkit" / "examples" / "chest.py").write_text("def build(): ...")
    (folder / ".venv" / "bin" / "python").symlink_to("/usr/bin/python3")
    monkeypatch.setattr(am, "kit_dir", lambda: folder)
    am._build.cache_clear()
    return folder


def test_the_kind_is_registered_and_defaults_to_our_agent_over_acp():
    kind = KINDS["asset_model"]
    assert kind.default_models() == {"author": "claude-code/sonnet"}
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


def test_without_a_kit_the_kind_says_how_to_set_it_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "model_kit_dir", lambda: "")
    with pytest.raises(ValueError, match="model_kit_dir"):
        am.kit_dir()
    monkeypatch.setattr(settings, "model_kit_dir", lambda: str(tmp_path))
    with pytest.raises(ValueError, match="uv sync"):
        am.kit_dir()


def test_a_checkout_without_its_venv_is_not_taken_for_a_built_site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / "modelkit").mkdir()
    (tmp_path / "pyproject.toml").write_text("")
    monkeypatch.setattr(settings, "model_kit_dir", lambda: str(tmp_path))
    with pytest.raises(ValueError, match="uv sync"):
        am.kit_dir()


def test_without_bubblewrap_nothing_is_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(am.shutil, "which", lambda _name: None)
    with pytest.raises(ValueError, match="bubblewrap"):
        am.sandbox(tmp_path, tmp_path, "")


@linux
def test_the_program_is_built_in_the_sandbox_and_its_faults_are_code_problems(kit: Path):
    assert am.code_checks({}, {"code": "fine"}) == []
    assert am.render({}, {"code": "fine"}) == (b"\x89PNG stand-in", "image/png")
    assert am.code_checks({}, {"code": "float stuck"}) == [("model", "a part floats"), ("test", "the lid lifts")]
    assert "boom" in am.code_checks({}, {"code": "crash"})[0][1]
    with pytest.raises(ValueError, match="no model"):
        am.render({}, {"code": "nopicture"})
    assert am.build({"code": "fine"})[0]["facts"]["secret"] is False  # no home inside
    assert [s.name for s in am.sources({})] == ["kit.md", "example_chest.py"]


@linux
def test_a_python_linked_through_an_alias_folder_still_starts(kit: Path, tmp_path: Path):
    # uv: .venv/bin/python -> cpython-3.13/bin/python3.13, and cpython-3.13 -> cpython-3.13.x.
    (tmp_path / "python-3.13.7" / "bin").mkdir(parents=True)
    (tmp_path / "python-3.13.7" / "bin" / "python3").symlink_to("/usr/bin/python3")
    (tmp_path / "python-3.13").symlink_to("python-3.13.7")
    (kit / ".venv" / "bin" / "python").unlink()
    (kit / ".venv" / "bin" / "python").symlink_to(tmp_path / "python-3.13" / "bin" / "python3")
    assert am.code_checks({}, {"code": "fine"}) == []


@linux
def test_links_inside_a_bound_interpreter_folder_are_not_made_again(kit: Path, tmp_path: Path):
    real = tmp_path / "python-3.13.7" / "bin"
    real.mkdir(parents=True)
    (real / "python3.13").write_bytes(b"")
    (real / "python3").symlink_to("python3.13")
    (tmp_path / "python-3.13").symlink_to("python-3.13.7")
    (kit / ".venv" / "bin" / "python").unlink()
    (kit / ".venv" / "bin" / "python").symlink_to(tmp_path / "python-3.13" / "bin" / "python3")
    argv = am.sandbox(kit, tmp_path, "")
    made = [argv[i + 2] for i, a in enumerate(argv) if a == "--symlink"]
    assert str(tmp_path / "python-3.13") in made
    assert str(real / "python3") not in made
    assert str(real.parent) in [argv[i + 1] for i, a in enumerate(argv) if a == "--ro-bind"]


def test_a_shallow_interpreter_never_binds_the_whole_filesystem(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(am.shutil, "which", lambda _name: "bwrap")
    monkeypatch.setattr(am.Path, "resolve", lambda self: Path("/opt/python3") if self.name == "python" else self)
    argv = am.sandbox(tmp_path, tmp_path, "")
    assert "/" not in [argv[i + 1] for i, a in enumerate(argv) if a == "--ro-bind"]


# The same contract as STANDIN, as the functions the eryx sandbox calls.
SITE_MAIN = """
import json
def run(source, out, views=None):
    out.mkdir(parents=True, exist_ok=True)
    code = source.read_text()
    if "crash" in code:
        raise RuntimeError("boom")
    try:
        import socket
        socket.create_connection(("example.com", 80), timeout=1)
        network = True
    except Exception:
        network = False
    report = {"problems": [], "failed_tests": [], "facts": {"views": views, "network": network}}
    (out / "report.json").write_text(json.dumps(report))
    (out / "look.png").write_bytes(b"picture")
"""


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "site"
    (folder / "modelkit").mkdir(parents=True)
    (folder / "modelkit" / "__init__.py").write_text("")
    (folder / "modelkit" / "__main__.py").write_text(SITE_MAIN)
    (folder / "modelkit" / "look.py").write_text("def views_from(views): return len(views)")
    monkeypatch.setattr(settings, "model_kit_dir", lambda: str(folder))
    am._build.cache_clear()
    return folder


def test_a_built_site_runs_the_program_in_eryx_with_no_network(site: Path):
    assert am.in_eryx(am.kit_dir())
    report, picture = am.build({"code": "x = 1"}, json.dumps([{}, {}]))
    assert report["facts"] == {"views": 2, "network": False}
    assert picture == b"picture"
    report, picture = am.build({"code": "crash"})
    assert "boom" in report["problems"][0]
    assert picture == b""
