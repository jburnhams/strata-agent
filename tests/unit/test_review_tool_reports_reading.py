"""Reported faults of the reading tools: a missing Grep path, comma line windows, inline source maps, and code tracebacks."""

from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import checkout

from strataagent import repotools, sandbox
from strataagent.tools import ToolContext, ToolResult, ToolSpec
from tests.utils.gitfixtures import git

BLOB = "eyJ2ZXJzaW9uIjozLCJzb3VyY2VzIjpbXX0" * 20


@pytest.fixture
def view(tmp_path: Path) -> repotools.RepoView:
    repo = tmp_path / "remote"
    (repo / "dist").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "uploadpack.allowFilter", "true")
    git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    (repo / "a.py").write_text("".join(f"x{i} = 1\n" for i in range(1, 31)))
    inline = f"//# sourceMappingURL=data:application/json;base64,{BLOB}"
    (repo / "dist" / "lib.js").write_text(f"function pad(a) {{ return a }}\n{inline}\n")
    (repo / "dist" / "lib.js.map").write_text('{"sourcesContent":["function pad(a) {}"]}\n')
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "c")
    head = git(repo, "rev-parse", "HEAD")
    return repotools.RepoView(checkout(repo.as_uri(), head, head, tmp_path / "work"))


def call(spec: ToolSpec, db_session: Session, **args: object) -> ToolResult:
    return spec.handler(ToolContext(session=db_session, run_id=1), dict(args))


def test_grep_says_a_path_is_missing(view: repotools.RepoView, db_session: Session) -> None:
    grep = repotools.make_grep(view)
    for more in ({}, {"multiline": True}, {"output": "files"}):
        got = call(grep, db_session, pattern="x1", paths=["src/a.py"], **more)
        assert got.is_error
        assert "no file at" in got.text
        assert "Did you mean: a.py?" in got.text
    part = call(grep, db_session, pattern="x1 ", paths=["a.py", "gone"])
    assert not part.is_error
    assert "from the other paths only" in part.text
    assert "a.py:1:x1 = 1" in part.text


@pytest.mark.parametrize(
    "args",
    [
        {"path": "a.py", "lines": "1-2, 9, 20-21"},
        {"path": "a.py", "lines": ["1-2", "9", "20-21"]},
        {"path": "a.py:1-2,9,20-21"},
        {"path": "a.py", "lines": "L1-L2;L9;L20-L21"},
    ],
)
def test_read_file_takes_several_windows(
    view: repotools.RepoView, db_session: Session, args: dict[str, object]
) -> None:
    got = call(repotools.make_read_file(view), db_session, **args)
    assert not got.is_error, got.text
    assert "lines 1-2 of 30" in got.text
    assert "lines 9-9 of 30" in got.text
    assert "lines 20-21 of 30" in got.text
    assert "x15 = 1" not in got.text


def test_two_numbers_alone_stay_one_window(view: repotools.RepoView, db_session: Session) -> None:
    for lines in ("5,9", [5, 9]):
        got = call(repotools.make_read_file(view), db_session, path="a.py", lines=lines)
        assert "lines 5-9 of 30" in got.text


def test_source_maps_are_left_out(view: repotools.RepoView, db_session: Session) -> None:
    found = call(repotools.make_definition(view), db_session, name="pad").text
    assert "dist/lib.js:1" in found
    assert "lib.js.map" not in found
    read = call(repotools.make_read_file(view), db_session, path="dist/lib.js").text
    grep = call(repotools.make_grep(view), db_session, pattern="sourceMappingURL").text
    for text in (found, read, grep):
        assert "[source map left out]" in text
        assert BLOB[:60] not in text


def test_a_code_error_names_its_line() -> None:
    error = sandbox.run_code("a = [1]\n\ndef f():\n    return a[5]\n\nf()").error
    assert error.startswith("The code failed: IndexError")
    assert "line 4, in f" in error
    assert "return a[5]" in error
