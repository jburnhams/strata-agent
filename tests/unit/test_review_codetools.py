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
