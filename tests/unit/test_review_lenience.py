from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import checkout

from strataagent import repogit, repotools
from strataagent.review import batching, findings
from strataagent.tools import ToolContext, ToolResult, ToolSpec, _normalise_args  # pyright: ignore[reportPrivateUsage]
from tests.utils.gitfixtures import make_remote


@pytest.fixture
def view(tmp_path: Path) -> repotools.RepoView:
    r = make_remote(tmp_path)
    return repotools.RepoView(checkout(r.url, r.head, r.main_tip, tmp_path / "work"))


def call(spec: ToolSpec, db_session: Session, **args: object) -> ToolResult:
    return spec.handler(ToolContext(session=db_session, run_id=1), dict(args))


def test_read_file_takes_the_shapes_models_write(view: repotools.RepoView, db_session: Session) -> None:
    read = repotools.make_read_file(view)
    two = call(read, db_session, path="src/app.py", lines="1-2, 5-6")
    assert "lines 1-2 of" in two.text
    assert "lines 5-6 of" in two.text
    for path in ("src/app.py:4-5", "src/app.py, lines 4-5"):
        assert "lines 4-5 of" in call(read, db_session, path=path).text
    (view.co.path / "src" / "only.tsx").write_text("x\n")
    assert "this is src/only.tsx" in call(read, db_session, path="src/only.ts").text
    (view.co.path / "src" / "pkg").mkdir()
    (view.co.path / "src" / "pkg" / "__init__.py").write_text("y = 1\n")
    assert "this is src/pkg/__init__.py" in call(read, db_session, path="src/pkg.py").text
    new = call(read, db_session, path="src/only.tsx", at="base")
    assert "read it without `at`" in new.text


def test_read_file_windows_a_large_file(view: repotools.RepoView, db_session: Session) -> None:
    (view.co.path / "big.txt").write_text("row\n" * 800_000)
    out = call(repotools.make_read_file(view), db_session, path="big.txt", lines="700000-700001")
    assert "lines 700000-700001 of 800000" in out.text


def test_grep_shows_the_match_in_a_long_line_and_reads_tabs(view: repotools.RepoView, db_session: Session) -> None:
    (view.co.path / "src" / "app.py").write_text("a" * 3000 + "NEEDLE" + "b" * 3000 + "\nx\ty\n")
    grep = repotools.make_grep(view)
    long = call(grep, db_session, pattern="NEEDLE")
    assert "NEEDLE" in long.text
    assert "chars]" in long.text
    assert "src/app.py:2:" in call(grep, db_session, pattern=r"x\ty").text
    assert repogit.to_posix(r"x\ty")[0] == "x\ty"
    batched = batching.batch_tools([grep])[0]
    assert "NEEDLE" in call(batched, db_session, pattern={"pattern": "NEEDLE"}).text
    assert "NEEDLE" in call(batched, db_session, patterns=[{"pattern": "NEEDLE"}]).text


def test_definition_puts_the_declaration_first(view: repotools.RepoView, db_session: Session) -> None:
    (view.co.path / "src" / "app.py").write_text("thing(1)\n\n\ndef thing(x):\n    return x\n")
    out = call(repotools.make_definition(view), db_session, name="thing")
    assert out.text.startswith("src/app.py:4")


def test_history_says_where_a_commit_went(view: repotools.RepoView, db_session: Session) -> None:
    history = repogit.make_history(view)
    missed = call(history, db_session, sha=view.co.head_sha, path="nowhere.txt")
    assert "No change to nowhere.txt" in missed.text
    assert "src/app.py" in missed.text
    mine = call(history, db_session, scope="pr")
    assert "src/app.py" in mine.text  # each commit's files
    assert "showing the newest 1 of" in call(history, db_session, scope="pr", limit=1).text or "(1)" in mine.text


def test_arguments_as_json_strings_and_long_titles() -> None:
    spec = ToolSpec(
        name="X",
        description="",
        parameters={"properties": {"findings": {"type": "array"}}},
        handler=lambda _c, _a: ToolResult(text=""),
        read_only=True,
    )
    assert _normalise_args(spec, {"findings": '[{"a": 1}]'}) == ({"findings": [{"a": 1}]}, 1)
    assert _normalise_args(spec, {"findings": "[oops"}) == ({"findings": "[oops"}, 0)
    found, problems = findings.parse_findings(
        [
            {
                "path": "a",
                "line": 1,
                "severity": "minor",
                "category": "bug",
                "title": "t" * 300,
                "body": "b" * 20,
                "evidence": "read it",
            }
        ]
    )
    assert not problems
    assert len(found[0].title) == 140


def test_a_batched_match_read_searches_the_whole_file(view: repotools.RepoView, db_session: Session) -> None:
    (view.co.path / "long.py").write_text("x\n" * 700 + "NEEDLE\n")
    read = batching.batch_tools([repotools.make_read_file(view)])[0]
    out = call(read, db_session, reads=[{"path": "long.py", "match": "NEEDLE"}])
    assert "701: NEEDLE" in out.text


def test_list_files_takes_other_names_for_its_arguments(view: repotools.RepoView, db_session: Session) -> None:
    spec = repotools.make_list_files(view)
    args, _ = _normalise_args(spec, {"dir": "src", "glob": ["*.py", "*.none"]})
    assert "src/app.py" in spec.handler(ToolContext(session=db_session, run_id=1), args).text
