import dataclasses
from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from strata_python.gitrepo import checkout

from strataagent import repotools
from strataagent.review import batching, followup
from strataagent.review.diff import ReviewDiff, build_diff
from strataagent.tools import ToolContext, ToolResult, ToolSpec
from tests.utils.gitfixtures import make_remote


@pytest.fixture
def view(tmp_path: Path) -> repotools.RepoView:
    r = make_remote(tmp_path)
    return repotools.RepoView(checkout(r.url, r.head, r.main_tip, tmp_path / "work"))


def call(spec: ToolSpec, db_session: Session, **args: object) -> ToolResult:
    return spec.handler(ToolContext(session=db_session, run_id=1), dict(args))


def test_grep_globs_narrow_the_paths(view: repotools.RepoView, db_session: Session) -> None:
    grep = repotools.make_grep(view)
    every = call(grep, db_session, pattern=".", glob=["*.py"], output="files").text.split("\n")
    assert "src/app.py" in every
    both = call(grep, db_session, pattern=".", paths=["src"], glob=["*.py"], output="files").text.split("\n")
    assert both
    assert all(f.startswith("src/") and f.endswith(".py") for f in both)
    spans = call(grep, db_session, pattern="price", paths=["src"], glob=["*.py"], multiline=True)
    assert "src/app.py:" in spans.text
    none = call(grep, db_session, pattern="price", paths=["src"], glob=["*.lock"])
    assert "nothing was searched" in none.text


def test_grep_searches_a_long_file_list_in_parts(
    view: repotools.RepoView, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    grep = repotools.make_grep(view)
    args: dict[str, object] = {"pattern": ".", "paths": ["."], "glob": ["**/*"], "output": "files"}
    whole = call(grep, db_session, **args).text
    monkeypatch.setattr(repotools, "PATHSPEC_BATCH", 1)
    assert call(grep, db_session, **args).text == whole


def test_a_follow_up_leaves_out_what_a_merge_of_the_base_brought(view: repotools.RepoView) -> None:
    full = build_diff(view.co)
    mine = full.files[0]
    theirs = dataclasses.replace(mine, path="from/main.py")
    inter = ReviewDiff(base_sha="a", head_sha="b", files=[mine, theirs], fmt=full.fmt)
    scope = followup.scope_of(inter, full, [])
    assert scope is not None
    assert [f.path for f in scope.files] == [mine.path]


def test_batched_items_share_the_budget(db_session: Session) -> None:
    assert batching._shares([10, 50_000, 50_000], 1010) == [10, 500, 500]  # pyright: ignore[reportPrivateUsage]

    def handle(_ctx: ToolContext, args: dict[str, object]) -> ToolResult:
        return ToolResult(text="x" * 50_000 if args["pattern"] == "big" else "small hit")

    spec = ToolSpec(name="Grep", description="", parameters={"properties": {}}, handler=handle, read_only=True)
    out = call(batching.batch_tools([spec])[0], db_session, patterns=["big", "little"])
    assert "small hit" in out.text
    assert "budget is shared" in out.text
    assert len(out.text) <= batching.MAX_BATCH_CHARS + 200
