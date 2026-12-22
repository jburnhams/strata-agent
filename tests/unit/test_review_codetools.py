import sys
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import checkout

from strataagent import sandbox
from strataagent.review import codetools, pipeline, tools
from strataagent.review.diff import build_diff
from strataagent.tools import ToolContext
from tests.utils.gitfixtures import make_remote

NEEDS_ERYX = pytest.mark.skipif(sys.version_info < (3, 12), reason="pyeryx has no wheel for Python 3.11")
pytestmark = pytest.mark.skipif(not sandbox.available(), reason="no sandbox can run here")


@pytest.fixture
def ws(tmp_path: Path) -> tools.ReviewWorkspace:
    r = make_remote(tmp_path)
    co = checkout(r.url, r.head, r.main_tip, tmp_path / "work")
    return tools.ReviewWorkspace(co=co, diff=build_diff(co), checks={}, require_isolation=False)


def run(specs: list, db_session: Session, code: str) -> dict:  # type: ignore[type-arg]
    spec = next(t for t in specs if t.name == "run_python")
    out = spec.handler(ToolContext(session=db_session, run_id=1), {"code": code})
    return {"error": out.is_error, "text": out.text}


def test_code_reads_the_checkout_through_the_repository_tools(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    specs = codetools.make_run_python(ws)
    assert {t.name for t in specs} == {"run_python", "get_python_docs"}
    out = run(specs, db_session, "print(read_file('src/app.py', start_line=4, end_line=5))")
    assert not out["error"]
    assert "out += item.price * item.qty" in out["text"]


def test_a_loop_of_searches_is_one_call_and_state_persists(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    specs = codetools.make_run_python(ws)
    out = run(specs, db_session, "hits = {n: grep(n, fixed=True) for n in ['price', 'qty']}\nprint(len(hits))")
    assert not out["error"]
    assert '"output": "2\\n"' in out["text"]
    assert not run(specs, db_session, "print(sorted(hits))")["error"]


def test_a_refused_path_is_an_exception_the_code_can_catch(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    specs = codetools.make_run_python(ws)
    code = "try:\n    read_file('../etc/passwd')\n    print('read')\nexcept Exception:\n    print('refused')"
    out = run(specs, db_session, code)
    assert not out["error"]
    assert "refused" in out["text"]


def test_code_reads_files_with_open_pathlib_and_walk_but_cannot_write(
    ws: tools.ReviewWorkspace, db_session: Session
) -> None:
    specs = codetools.make_run_python(ws)
    out = run(
        specs,
        db_session,
        "import pathlib, os\nprint(open('src/app.py').read().count('item'))\n"
        "print(sorted(str(p) for p in pathlib.Path('.').rglob('*.py'))[:2])\nprint(glob('src/*.py'))\nprint(len(list(os.walk('.'))) > 0)",
    )
    assert not out["error"], out["text"]
    assert "src/app.py" in out["text"]
    write = run(specs, db_session, "open('x.txt', 'w').write('x')")
    assert write["error"]
    assert "Hint: reads are inside the checkout only" in write["text"]


def test_diff_and_changed_files_are_helpers_and_a_missing_module_gets_a_hint(
    ws: tools.ReviewWorkspace, db_session: Session
) -> None:
    specs = codetools.make_run_python(ws)
    out = run(specs, db_session, "print([f['path'] for f in changed_files()])\nprint(len(diff()) > 0)")
    assert not out["error"], out["text"]
    assert "src/app.py" in out["text"] or "uv.lock" in out["text"]
    bad = run(specs, db_session, "import subprocess")
    assert bad["error"]
    assert "Hint: no commands or network" in bad["text"]


def test_a_runner_that_cannot_reach_the_host_is_not_offered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sandbox, "runner", lambda *_: sandbox.RUNNERS["subprocess"])
    assert not codetools.chosen({"run_python": 100}, {"repo": "o/r", "number": 1, "head_sha": "a"})


# --- the other engines: JavaScript (QuickJS) and eryx ---


def _use(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    r = sandbox.RUNNERS[name]
    assert r.available(), f"{name} is not installed: `uv sync --extra engines`"
    monkeypatch.setattr(sandbox, "runner", lambda *_: r)


def _run_named(specs: list, db_session: Session, tool: str, code: str) -> dict:  # type: ignore[type-arg]
    spec = next(t for t in specs if t.name == tool)
    out = spec.handler(ToolContext(session=db_session, run_id=1), {"code": code})
    return {"error": out.is_error, "text": out.text}


def test_javascript_reads_the_checkout_through_the_same_tools(
    ws: tools.ReviewWorkspace, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use("quickjs", monkeypatch)
    specs = codetools.make_run_python(ws)
    assert {t.name for t in specs} == {"run_javascript", "get_javascript_docs"}

    def js(code: str) -> dict:  # type: ignore[type-arg]
        return _run_named(specs, db_session, "run_javascript", code)

    assert "item.price * item.qty" in js("console.log(read_file('src/app.py', 4, 5))")["text"]
    assert "def total" in js("console.log(read_text('src/app.py'))")["text"]
    assert "src/app.py" in js("console.log(glob('src/*.py').join(','))")["text"]
    assert "price" in js("console.log(grep('price', {fixed: true, ignored: 1}))")["text"]
    assert "src/app.py" in js("console.log(changed_files().map(f => f.path).join(','))")["text"]
    assert "qty" in js("console.log(diff('src/app.py'))")["text"]
    assert js("console.log(list_files('src'))")["text"]
    assert "console.log" in js("console.log(get_javascript_docs())")["text"]
    for bad in ("read_text('../x')", "glob('../*')", "glob('/etc/*')", "read_text('src')", "read_text('nope.py')"):
        assert js(f"try {{ {bad}; console.log('read') }} catch (e) {{ console.log('refused') }}")["text"].count(
            "refused"
        )
    assert codetools.prompt_note() == codetools.PROMPT_NOTE_JS


@NEEDS_ERYX
def test_eryx_calls_the_tools_with_await_and_explains_what_it_lacks(
    ws: tools.ReviewWorkspace, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use("eryx", monkeypatch)
    specs = codetools.make_run_python(ws)
    out = run(specs, db_session, "print(await read_file('src/app.py', start_line=4, end_line=5))")
    assert "item.price * item.qty" in out["text"]
    docs = run(specs, db_session, "print(await get_python_docs())")
    assert "await" in docs["text"]
    failed = run(specs, db_session, "import subprocess\nsubprocess.run(['git', 'log'])")
    assert failed["error"]
    assert "Hint" in failed["text"]
    assert codetools.prompt_note() == codetools.PROMPT_NOTE_ERYX


def test_a_pull_request_draws_its_sandbox_engine_and_the_note_follows_it() -> None:
    assert sandbox.runner("monty") is not None
    assert codetools.prompt_note("monty") == codetools.PROMPT_NOTE
    rt = SimpleNamespace(sandbox_engines=["monty", "eryx"])
    drawn = {pipeline.engine_for(cast(pipeline.ReviewRuntime, rt), {"repo": "o/r", "number": n}) for n in range(20)}
    assert drawn == {"monty", "eryx"}
    assert pipeline.engine_for(cast(pipeline.ReviewRuntime, SimpleNamespace()), {"repo": "o/r", "number": 1}) == ""


def test_the_named_engine_not_the_setting_decides_whether_run_python_is_offered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Unavailable:
        hosted = True

        def available(self) -> bool:
            return False

    monkeypatch.setitem(sandbox.RUNNERS, "eryx", cast(sandbox.Runner, Unavailable()))
    data = {"repo": "o/r", "number": 1, "head_sha": "a"}
    assert codetools.chosen({"run_python": 100}, data, "monty")
    assert not codetools.chosen({"run_python": 100}, data, "eryx")
