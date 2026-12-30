from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import checkout

from strataagent.review import batching, tools
from strataagent.review.diff import build_diff
from strataagent.tools import ToolContext
from tests.utils.gitfixtures import make_remote


@pytest.fixture
def ws(tmp_path: Path) -> tools.ReviewWorkspace:
    r = make_remote(tmp_path)
    co = checkout(r.url, r.head, r.main_tip, tmp_path / "work")
    return tools.ReviewWorkspace(co=co, diff=build_diff(co), checks={}, require_isolation=False)


def test_the_review_tools_take_batches(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    specs = {t.name: t for t in tools.review_tools(ws)}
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
    assert "src/app.py" in specs["Grep"].handler(ctx, {"pattern": "price", "fixed": True}).text  # the plain call


def test_a_batch_is_limited_and_says_what_it_did_not_run(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    specs = {t.name: t for t in tools.review_tools(ws)}
    ctx = ToolContext(session=db_session, run_id=1)
    out = specs["Grep"].handler(ctx, {"patterns": [f"p{i}" for i in range(batching.MAX_BATCH + 2)]})
    assert out.text.count("[not run:") == 2
    assert specs["Grep"].handler(ctx, {"patterns": ["x"], "paths": ["../etc"]}).is_error  # every item failed: an error


def test_a_batch_argument_is_in_the_schema_and_only_the_two_tools_have_one(ws: tools.ReviewWorkspace) -> None:
    specs = {t.name: t for t in tools.review_tools(ws)}
    assert "reads" in specs["ReadFile"].parameters["properties"]
    assert "patterns" in specs["Grep"].parameters["properties"]
    assert specs["ReadFile"].parameters["required"] == []
    assert specs["Grep"].parameters["required"] == []
    assert "reads" not in specs["Outline"].parameters["properties"]


def test_a_batch_stays_under_the_spill_limit_and_says_when_it_cut(
    ws: tools.ReviewWorkspace, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert batching.MAX_BATCH_CHARS < 24_000
    monkeypatch.setattr(batching, "MAX_BATCH_CHARS", 300)
    specs = {t.name: t for t in tools.review_tools(ws)}
    ctx = ToolContext(session=db_session, run_id=1)
    out = specs["ReadFile"].handler(ctx, {"reads": [{"path": "uv.lock"}] * batching.MAX_BATCH})
    assert out.truncated
    assert "[cut:" in out.text or "[not run:" in out.text


def test_reads_beside_top_level_paths_answers_the_windows(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    specs = {t.name: t for t in tools.review_tools(ws)}
    ctx = ToolContext(session=db_session, run_id=1)
    out = specs["ReadFile"].handler(
        ctx, {"paths": ["uv.lock", "src/app.py"], "reads": [{"path": "src/app.py", "start_line": 4, "end_line": 5}]}
    )
    assert out.text.count("=== ") == 1
    assert "out += item.price * item.qty" in out.text


def test_reads_take_the_shared_path_and_short_line_names(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    specs = {t.name: t for t in tools.review_tools(ws)}
    ctx = ToolContext(session=db_session, run_id=1)
    out = specs["ReadFile"].handler(ctx, {"path": "src/app.py", "reads": [{"start": 4, "end": 5}]})
    assert "=== src/app.py 4-5" in out.text
    assert "out += item.price * item.qty" in out.text
    assert not out.is_error


def test_a_batch_is_an_error_when_every_item_that_ran_failed_even_if_some_were_skipped(
    ws: tools.ReviewWorkspace, db_session: Session
) -> None:
    specs = {t.name: t for t in tools.review_tools(ws)}
    ctx = ToolContext(session=db_session, run_id=1)
    out = specs["Grep"].handler(ctx, {"patterns": ["x"] * (batching.MAX_BATCH + 2), "paths": ["../etc"]})
    assert out.is_error
    assert out.text.count("[not run:") == 2


def test_a_diff_is_read_on_from_an_offset(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    diff = {t.name: t for t in tools.review_tools(ws)}["FileDiff"]
    ctx = ToolContext(session=db_session, run_id=1)
    whole = diff.handler(ctx, {"path": "src/app.py"}).text
    assert diff.handler(ctx, {"path": "src/app.py", "offset": 10}).text == whole[10:]
    assert "is past its end" in diff.handler(ctx, {"path": "src/app.py", "offset": len(whole)}).text


def test_many_patterns_share_a_budget_and_reads_take_chars(ws: tools.ReviewWorkspace, db_session: Session) -> None:
    specs = {t.name: t for t in tools.review_tools(ws)}
    ctx = ToolContext(session=db_session, run_id=1)
    many = specs["Grep"].handler(ctx, {"patterns": [".", "e", "a"], "paths": ["uv.lock", "src"]}).text
    assert all(part.count("\n") <= 23 for part in many.split("=== grep ")[1:])
    cut = specs["ReadFile"].handler(ctx, {"reads": [{"path": "src/app.py", "start_line": 4, "chars": "1-3"}]}).text
    assert "chars]" in cut
