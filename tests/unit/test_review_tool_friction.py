"""Problem reports about the reading tools (December 2026): each test is one that was hit."""

from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import Checkout

from strataagent.repotools import RepoView, make_grep, make_list_files, make_read_file
from strataagent.review.query import _columns, make_query, pick, rows_of  # pyright: ignore[reportPrivateUsage]
from strataagent.tools import ToolContext
from tests.utils.gitfixtures import git


@pytest.fixture
def view(tmp_path: Path) -> RepoView:
    lock = '{"packages": {"": {"name": "app"}, "node_modules/a.js": {"version": "1.0.0", "dependencies": {"b": "1"}}}}'
    head = tmp_path / "repo"
    head.mkdir()
    for name, text in (
        {
            "lock.json": lock,
            "levels.json": '{"levels": [{"chapter": 1}], "title": "x"}',
            "src/client-log.ts": "one\ntwo\nthree\n",
            "long.txt": "a" * 3000 + "END\n",
            "values.json": '{"a": {"Value": 42, "unit": "ms"}}',
            "list.json": '[{"key": "FOO", "value": "bar", "secret": false}]',
        }
    ).items():
        (head / name).parent.mkdir(parents=True, exist_ok=True)
        (head / name).write_text(text)
    git(head, "init", "-q")
    git(head, "add", "-A")
    git(head, "commit", "-qm", "files")
    sha = git(head, "rev-parse", "HEAD").strip()
    return RepoView(co=Checkout(path=head, url="", head_sha=sha, base_sha=sha))


def run(spec: Any, **args: Any) -> str:
    return spec.handler(ToolContext(session=cast(Session, None), run_id=1), args).text  # these tools never touch it


def test_query_quoted_keys_value_column_and_help(view: RepoView) -> None:
    q = make_query(view)
    assert pick({"a.js": 1}, '"a.js"') == 1
    assert "1.0.0" in run(q, path="lock.json", pointer="packages", sql="select json_extract(value,'$.version') from t")
    one = run(q, path="lock.json", pointer='packages."node_modules/a.js"', sql="select key from t")
    assert "dependencies" in one
    failed = run(q, path="levels.json", sql="select chapter from t")
    assert "is a column under `pointer`: levels" in failed


def test_grep_and_files(view: RepoView) -> None:
    g = make_grep(view)
    assert 'call ReadFile with path "long.txt"' in run(g, pattern="", paths=["long.txt"])
    assert "pass skip=1" in run(g, pattern="o", paths=["src"], max_matches=1)
    second = run(g, pattern="o", paths=["src"], max_matches=1, skip=1)
    assert "client-log.ts:2:two" in second
    assert "client-log.ts:1:one" not in second
    assert "is past the last" in run(g, pattern="o", paths=["src"], context=1, skip=5)
    assert "is a glob" in run(g, pattern="", paths=["src/**/*.ts"])
    assert "client-log.ts" in run(make_list_files(view), pattern="**/clientLog*")


def test_read_file_chars_and_bare_name(view: RepoView) -> None:
    r = make_read_file(view)
    assert "END" in run(r, path="long.txt", chars="2900-3003")
    assert "this is src/client-log.ts" in run(r, path="client-log.ts")
    assert "No file in this repository is named nope.ts" in run(r, path="nope.ts")


def test_grep_says_results_are_from_the_other_paths(view: RepoView) -> None:
    out = run(make_grep(view), pattern="one", paths=["src", "nowhere/x"])
    assert "results below are from the other paths only" in out


def test_query_keeps_empty_keys_and_real_value_fields(view: RepoView) -> None:
    q = make_query(view)
    doc = {"packages": {"": {"name": "app"}}}
    assert pick(doc, 'packages.""') == {"name": "app"}
    out = run(q, path="values.json", sql="select key, Value from t")
    assert "a\t42" in out
    starred = run(q, path="values.json", sql="select * from t")
    assert "ms" in starred
    assert "42" in starred
    listed = run(q, path="list.json", sql="select * from t")
    assert "secret" in listed
    assert "bar" in listed


def test_read_file_refuses_a_chars_range_that_is_not_one(view: RepoView) -> None:
    r = make_read_file(view)
    for bad in ("abc", "200-100", "10-0"):
        assert "is not a range" in run(r, path="long.txt", chars=bad)


def test_the_column_hint_matches_the_table() -> None:
    mixed = {"a": {"foo": 1}, "b": 2, "c": 3}
    assert _columns(mixed) == {n.lower() for n in rows_of(mixed)[0]}
