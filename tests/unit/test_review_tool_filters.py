from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import checkout

from strataagent import repogit, repotools
from strataagent.review.findings import shown_lines
from strataagent.tools import ToolContext, ToolResult, ToolSpec
from tests.utils.gitfixtures import make_remote


@pytest.fixture
def view(tmp_path: Path) -> repotools.RepoView:
    r = make_remote(tmp_path)
    return repotools.RepoView(checkout(r.url, r.head, r.main_tip, tmp_path / "work"))


def call(spec: ToolSpec, db_session: Session, **args: object) -> ToolResult:
    return spec.handler(ToolContext(session=db_session, run_id=1), dict(args))


def test_braces_expand_and_plain_braces_stay() -> None:
    assert repogit.expand_braces("a/{b,c}.{ts,js}") == ["a/b.ts", "a/b.js", "a/c.ts", "a/c.js"]
    assert repogit.expand_braces("x/{a,b{1,2}}") == ["x/a", "x/b1", "x/b2"]
    assert repogit.expand_braces("{{name}}.py") == ["{{name}}.py"]
    huge = "{a,b,c,d,e}" * 4
    assert repogit.expand_braces(huge) == [huge]


def test_list_files_and_read_file_take_braces(view: repotools.RepoView, db_session: Session) -> None:
    listed = call(repotools.make_list_files(view), db_session, pattern="**/{uv.lock,app.py}")
    assert "src/app.py" in listed.text
    assert "uv.lock" in listed.text
    read = call(repotools.make_read_file(view), db_session, path="src/{app,nope}.py")
    assert "src/app.py @" in read.text


def test_grep_takes_braces_and_names_filters_that_match_no_file(view: repotools.RepoView, db_session: Session) -> None:
    grep = repotools.make_grep(view)
    both = call(grep, db_session, pattern="price", glob=["src/**/*.{py,ts}"])
    assert "src/app.py:" in both.text
    assert "no file at" not in both.text
    assert "src/app.py:" in call(grep, db_session, pattern="price", paths=["src/{app,nope}.py"]).text
    some = call(grep, db_session, pattern="price", glob=["nope/**", "src/**"])
    assert "matches 'nope/**': nothing was searched there" in some.text
    assert "src/app.py:" in some.text
    none = call(grep, db_session, pattern="price", paths=["gone"], output="files")
    assert none.is_error
    assert "matches 'gone'" in none.text
    assert "No matches" not in none.text
    assert "no file at" not in call(grep, db_session, pattern="price", paths=["."], exclude=["nope/**"]).text
    assert "matches 'nope/**'" in call(grep, db_session, pattern="price", glob="nope/**", multiline=True).text


def test_shown_lines_are_ranges_nearest_the_asked_line() -> None:
    assert shown_lines(frozenset({4, 5, 6, 9}), 1) == "4-6, 9"
    assert shown_lines(frozenset(), 1) == "none"
    many = shown_lines(frozenset(range(1, 200, 2)), 199)
    assert many.startswith("161, ")
    assert "nearest line 199" in many


def test_grep_checks_every_filter(view: repotools.RepoView, db_session: Session) -> None:
    out = call(repotools.make_grep(view), db_session, pattern="price", paths=["src"] * 13 + ["gone"])
    assert "matches 'gone'" in out.text
