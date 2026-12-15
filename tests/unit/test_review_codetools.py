from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import checkout

from strataagent import sandbox
from strataagent.review import codetools, tools
from strataagent.review.diff import build_diff
from strataagent.tools import ToolContext
from tests.utils.gitfixtures import make_remote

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


def test_batch_tools_answer_several_ranges_and_patterns_in_one_call(
    ws: tools.ReviewWorkspace, db_session: Session
) -> None:
    specs = {t.name: t for t in codetools.batch_tools(tools.review_tools(ws))}
    ctx = ToolContext(session=db_session, run_id=1)
    read = specs["ReadFile"].handler(
        ctx, {"reads": [{"path": "src/app.py", "start_line": 4, "end_line": 5}, {"path": "nope.py"}]}
    )
    assert "=== src/app.py 4-5" in read.text
    assert "out += item.price * item.qty" in read.text
    assert "=== nope.py" in read.text
    assert not read.is_error  # one of two answered
    grep = specs["Grep"].handler(ctx, {"patterns": ["price", "qty"], "fixed": True})
    assert "=== grep price" in grep.text
    assert "=== grep qty" in grep.text
    one = specs["Grep"].handler(ctx, {"pattern": "price", "fixed": True})
    assert "src/app.py" in one.text  # without a batch argument it is the plain tool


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
