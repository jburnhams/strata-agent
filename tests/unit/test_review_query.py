"""`Query` over a real checkout: a data file asked in SQL, summarised, and compared with the pull request's base."""

import json
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import checkout

from strataagent.repotools import RepoView
from strataagent.review import context, pipeline, query
from strataagent.tools import ToolContext, ToolResult
from tests.utils.gitfixtures import git

LOCK = '[[package]]\nname = "httpx"\nversion = "{}"\n\n[[package]]\nname = "{}"\nversion = "1.0"\n'


@pytest.fixture
def ws(tmp_path: Path) -> RepoView:
    repo = tmp_path / "remote"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "uploadpack.allowFilter", "true")
    git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    (repo / "uv.lock").write_text(LOCK.format("0.27.0", "gone"))
    (repo / "words.json").write_text(json.dumps({"words": [{"id": "a", "level": 1}]}))
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "base")
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "pr")
    (repo / "uv.lock").write_text(LOCK.format("0.28.1", "new"))
    words = [{"id": "a", "level": 1}, {"id": "b", "Level": 2, "tags": ["x"]}, {"id": "b", "level": 2}]
    (repo / "words.json").write_text(json.dumps({"words": words}))
    (repo / "rows.csv").write_text("id,n\na,1\nb,2\n")
    (repo / "bad.json").write_text("{")
    (repo / "notes.md").write_text("x")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "pr")
    head = git(repo, "rev-parse", "HEAD")
    return RepoView(co=checkout(repo.as_uri(), head, base, tmp_path / "work"))


def ask(ws: RepoView, db_session: Session, **args: object) -> ToolResult:
    return query.make_query(ws).handler(ToolContext(session=db_session, run_id=1), dict(args))


def test_sql_over_a_node_of_the_file(ws: RepoView, db_session: Session) -> None:
    out = ask(
        ws, db_session, path="words.json", pointer="words", sql="SELECT id, count(*) n FROM t GROUP BY id HAVING n > 1"
    )
    assert out.text == "1 row\nid\tn\nb\t2"
    assert ask(ws, db_session, path="words.json", pointer="words.*.id", sql="SELECT count(*) FROM t").text.endswith(
        "\n3"
    )
    assert ask(ws, db_session, path="rows.csv", sql="SELECT sum(n) FROM t").text.endswith("\n3")
    old = ask(ws, db_session, path="words.json", pointer="words", sql="SELECT count(*) FROM t", at="base")
    assert old.text.endswith("\n1")


def test_the_shape_of_a_file_without_sql(ws: RepoView, db_session: Session) -> None:
    out = ask(ws, db_session, path="words.json", pointer="words").text
    assert out.startswith("list of 3\nas table t: 3 rows, columns id, level, tags\n")


def test_changes_against_the_base(ws: RepoView, db_session: Session) -> None:
    assert ask(ws, db_session, path="uv.lock", changes=True).text == (
        "3 packages differ\nremoved  gone 1.0\nchanged  httpx 0.27.0 -> 0.28.1\nadded    new 1.0"
    )
    rows = ask(ws, db_session, path="words.json", pointer="words", changes=True).text
    assert rows.startswith("2 rows differ (1 before, 3 after)\nadded    ")


@pytest.mark.parametrize(
    ("args", "why"),
    [
        ({"path": "notes.md"}, "Query reads"),
        ({"path": "bad.json"}, "does not parse"),
        ({"path": "../x.json"}, "'..'"),
        ({"path": "none.json"}, "is not a file"),
        ({"path": "words.json", "pointer": "nope"}, "there: words"),
        ({"path": "rows.csv", "sql": "DELETE FROM t"}, "not authorized"),
        ({"path": "rows.csv", "sql": "ATTACH 'x.db' AS x"}, "not authorized"),
        ({"path": "rows.csv", "sql": "PRAGMA table_info(t)"}, "not authorized"),
        ({"path": "rows.csv", "sql": "SELECT 1; SELECT 2"}, "one SELECT only"),
    ],
)
def test_refusals_say_why(ws: RepoView, db_session: Session, args: dict[str, str], why: str) -> None:
    out = ask(ws, db_session, **args)
    assert out.is_error
    assert why in out.text


def test_a_query_that_never_ends_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(query, "SQL_SECONDS", 0.05)
    with pytest.raises(query.Unreadable, match="interrupted"):
        query.run_sql(
            ["a"], [[1]], "WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM r) SELECT sum(i) FROM r"
        )


def test_long_context_doubles_every_limit_and_never_lowers_one() -> None:
    limits = context.parse_limits("a=100000,b=200000,c=400000")
    longer = context.lengthened(limits, "unnamed>free")
    assert dict(longer) == {"a": 200_000, "b": 320_000, "c": 400_000, "unnamed": 300_000}
    assert [t for _, t in longer] == sorted(t for _, t in longer)


def test_a_drawn_pull_request_is_held_to_the_longer_limits(tmp_path: Path) -> None:
    limits = context.parse_limits("m=100000")
    data = {"repo": "ada/app", "number": 1}
    for share, limit in ((0, 100_000), (100, 200_000)):
        rt = pipeline.ReviewRuntime(
            gh=cast(Any, None),
            cfg=cast(Any, None),
            workroot=tmp_path,
            model="m",
            context_limits=limits,
            tool_shares={"LongContext": share},
        )
        assert pipeline.limits_for(rt, data, "m") == [("m", limit)]
        assert pipeline.context_facts(rt, data)["context_limit"] == limit


def test_formats_nodes_and_differences(ws: RepoView, db_session: Session) -> None:
    assert query.parse("a.jsonl", b'{"a": 1}\n\n{"a": 2}\n') == [{"a": 1}, {"a": 2}]
    assert query.parse("a.tsv", b"x\ty\n1\t2\n") == [{"x": "1", "y": "2"}]
    assert query.pick({"a": {"b": {"c": 1}, "d": {}}}, "a.*.c") == [1]
    with pytest.raises(query.Unreadable, match="needs an object or a list"):
        query.pick({"a": 1}, "a.*")
    columns, rows = query.rows_of({"k": {"n": 2**70, "o": {"p": 1}}, "j": 3})
    assert columns == ["key", "n", "o", "value"]
    assert rows[0][1:3] == [str(2**70), '{"p": 1}']
    assert query.changes("a.json", {"a": 1, "b": 2}, {"a": 3, "c": 4}).splitlines() == [
        "3 keys differ",
        "added    c: 4",
        "removed  b: 2",
        "changed  a: 1 -> 3",
    ]
    npm = {"packages": {"": {}, "node_modules/a": {"version": "1"}}}
    assert query.changes("package-lock.json", npm, {"packages": {}}) == "1 packages differ\nremoved  a 1"
    moved = {"package": [{"name": "g", "version": "1", "source": {"git": "u#" + "b" * 40}}]}
    assert "added    g 1 @bbbbbbbbbb" in query.changes("uv.lock", {"package": []}, moved)
    many = query.changes("a.json", [], list(range(query.MAX_CHANGES + 5)))
    assert many.endswith("[5 more: narrow with `pointer`]")
    wide = ask(ws, db_session, path="words.json", pointer="words", sql="SELECT printf('%.*c', 900, 'x') FROM t")
    assert "[cut]" in wide.text
    assert "there: list of 3" in ask(ws, db_session, path="words.json", pointer="words.9").text
