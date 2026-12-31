"""A pull request over the size limits is split between reviewers and read in pages (review/large.py, `ReviewRuntime.large_prs`)."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session
from strata_python.http_server import ScriptedServer

from strataagent import llm, settings
from strataagent.review import bench, dispatcher, large, pipeline, runtime
from strataagent.review.diff import FileDiff, ReviewDiff
from strataagent.review.pipeline import Scope
from tests.unit.test_engine import FakeLlm
from tests.unit.test_review_bench import env_for
from tests.unit.test_review_passes import at, done
from tests.utils.gitfixtures import Remote, make_remote
from tests.utils.review_fixtures import REPO


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    return make_remote(tmp_path)


@pytest.fixture(autouse=True)
def small_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fixture's diff is a few hundred lines: the limits are lowered so it counts as a large pull request."""
    monkeypatch.setattr(pipeline, "MAX_REVIEW_LINES", 5)


def run(remote: Remote, tmp_path: Path, db: Session, fake: FakeLlm, **kw: Any) -> dict[str, Any]:
    return bench.run_bench_task(
        db, env=env_for(remote, tmp_path), model="test-model", llm_client=fake, workdir=tmp_path / "work", **kw
    )


def text_of(req: llm.LlmRequest) -> str:
    content = req.messages[0]["content"]
    return content if isinstance(content, str) else json.dumps(content)


def file_diff(path: str, rows: int, status: str = "M") -> FileDiff:
    body = "".join(f"@@ -{i},1 +{i},1 @@\n+line {i} of {path}\n" for i in range(1, rows + 1))
    return FileDiff(
        path=path,
        old_path=None,
        status=status,
        added=rows,
        removed=0,
        header=f"--- {path}",
        hunks=body,
        anchors=frozenset(range(1, rows + 1)),
    )


def diff_of(*sizes: tuple[str, int]) -> ReviewDiff:
    return ReviewDiff(base_sha="b" * 40, head_sha="h" * 40, files=[file_diff(p, n) for p, n in sizes], fmt="unified")


# --- the plan --------------------------------------------------------------------------------------------------------------------


def test_a_diff_that_fits_one_page_is_one_group() -> None:
    plan = large.make_plan(diff_of(("a.py", 3), ("b.py", 3)))
    assert [g.paths for g in plan.groups] == [["a.py", "b.py"]]
    assert plan.groups[0].pages == 1


def test_files_are_cut_into_runs_in_patch_order_of_near_equal_size() -> None:
    diff = diff_of(*[(f"f{i}.py", 10) for i in range(8)])
    one = large.file_chars(diff.files[0], "unified")
    plan = large.make_plan(diff, page_chars=2 * one + 10)
    assert [len(g.paths) for g in plan.groups] == [2, 2, 2, 2]
    assert [p for g in plan.groups for p in g.paths] == [f.path for f in diff.files]  # every file once, in order
    assert [g.index for g in plan.groups] == [1, 2, 3, 4]


def test_the_group_count_stops_at_the_most() -> None:
    diff = diff_of(*[(f"f{i}.py", 10) for i in range(40)])
    plan = large.make_plan(diff, page_chars=500)
    assert len(plan.groups) == large.MAX_GROUPS
    assert sorted(p for g in plan.groups for p in g.paths) == sorted(f.path for f in diff.files)
    assert all(g.pages >= 1 for g in plan.groups)


def test_one_file_over_a_page_is_cut_into_parts_that_each_name_the_file() -> None:
    diff = diff_of(("big.py", 200), ("small.py", 2))
    pages = large.render_pages(diff.files, "unified", 1000)
    assert len(pages) > 2
    parts = [p for p in pages if p.startswith("--- big.py")]
    assert len(parts) > 1
    assert all(f"[part {i} of {len(parts)} of this file's diff]" in p for i, p in enumerate(parts, start=1))
    assert pages[-1].startswith("--- small.py")
    assert large.render_pages([], "unified") == [""]


def test_a_plan_survives_the_pipeline_state() -> None:
    plan = large.make_plan(diff_of(("a.py", 30), ("b.py", 30)), page_chars=600)
    assert large.Plan.from_json(json.loads(json.dumps(plan.to_json()))) == plan


def test_the_diff_of_a_group_holds_only_its_files() -> None:
    diff = diff_of(("a.py", 1), ("b.py", 1), ("c.py", 1))
    sub = large.subdiff(diff, ["c.py", "a.py", "gone.py"])
    assert [f.path for f in sub.files] == ["c.py", "a.py"]
    assert not sub.anchorable("b.py", 1)
    assert sub.anchorable("a.py", 1)


def test_the_manifest_names_every_file_with_its_group_and_folds_the_others_when_there_are_very_many(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    diff = diff_of(("a/x.py", 1), ("a/y.py", 1), ("b/z.py", 1))
    plan = large.make_plan(diff, page_chars=60)
    assert len(plan.groups) == 3
    rows = large.manifest(diff, plan, plan.groups[0]).splitlines()
    assert rows[0].startswith("M a/x.py (+1 -0) [group 1]")
    assert rows[2].endswith("[group 3]")
    monkeypatch.setattr(large, "MAX_MANIFEST_ROWS", 1)
    folded = large.manifest(diff, plan, plan.groups[0]).splitlines()
    assert folded[0].startswith("M a/x.py")
    assert "by folder" in folded[1]
    assert any(r.strip().startswith("group 2: a (1)") for r in folded)
    assert any(r.strip().startswith("group 3: b (1)") for r in folded)


def test_an_elided_file_says_to_read_it() -> None:
    diff = diff_of(("a.py", 1))
    diff.files[0].elided = "too long"
    plan = large.make_plan(diff)
    assert "[hunks elided: too long; read it with ReadFile]" in large.manifest(diff, plan, plan.groups[0])


def test_the_turn_budget_grows_with_the_pages() -> None:
    assert [large.turn_target(n) for n in (1, 2, 9)] == [12, 24, 60]
    assert [large.worker_turns(n) for n in (1, 2, 9)] == [40, 55, 100]


def test_the_diff_page_tool_returns_a_page_and_refuses_one_that_is_not() -> None:
    tool = large.make_diff_page(["first\n", "second\n"])
    assert "second" in tool.handler(None, {"page": 2}).text  # pyright: ignore[reportArgumentType]
    for bad in (0, 3, "2", True, None):
        res = tool.handler(None, {"page": bad})  # pyright: ignore[reportArgumentType]
        assert res.is_error
        assert "1 to 2" in res.text


def test_the_opening_gives_the_first_page_and_says_how_to_fetch_the_rest() -> None:
    diff = diff_of(("a.py", 30), ("b.py", 30))
    plan = large.make_plan(diff, page_chars=600)
    pages = large.render_pages(large.files_in(diff, plan.groups[0].paths), "unified", 600)
    opening = large.group_opening(diff, plan.groups[0], pages)
    assert "<your_files>\nM a.py (+30 -0)\n</your_files>" in opening
    assert f"<diff_page 1 of {len(pages)}" in opening
    assert (f"DiffPage(page=2..{len(pages)})" in opening) == (len(pages) > 1)


# --- the review ------------------------------------------------------------------------------------------------------------------


def test_a_large_pr_is_reviewed_by_its_group_reviewers_not_the_single_one(
    remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    fake = FakeLlm([done([at(13)], "Looked at the whole PR.")])
    out = run(remote, tmp_path, db_session, fake)
    assert len(fake.requests) == 1  # one group, one reviewer
    req = fake.requests[0]
    assert "reviewer 1 of 1" in req.system
    assert "<your_files>" in text_of(req)
    assert "<changed_files>" in text_of(req)
    assert "[group 1]" in text_of(req)
    assert [f["file"] for f in out["findings"]] == ["src/app.py"]
    assert out["large"]["groups"][0]["pages"] == 1
    assert [c["stage"] for c in out["candidates"]] == ["w1"]
    assert "large_prs" in out


def test_each_group_gets_its_own_reviewer(
    remote: Remote, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(large, "PAGE_CHARS", 500)
    fake = FakeLlm([done([], f"group {i}") for i in range(1, large.MAX_GROUPS + 1)])
    out = run(remote, tmp_path, db_session, fake)
    groups = out["large"]["groups"]
    n = len(groups)
    assert n >= 2
    assert sum(g["files"] for g in groups) == 5  # every changed file is read once
    assert len(fake.requests) == n
    assert [f"reviewer {i} of {n}" in fake.requests[i - 1].system for i in range(1, n + 1)] == [True] * n
    assert out["findings"] == []
    assert out["pool"]["stages"] == {f"w{i}": 0 for i in range(1, n + 1)}


def test_a_group_reviewer_that_does_not_finish_does_not_lose_the_others(
    remote: Remote, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(large, "PAGE_CHARS", 500)
    blocked = llm.LlmResponse(
        tool_calls=[
            llm.LlmToolCall(
                id="b", name="Complete", arguments={"status": "blocked", "summary": "cannot tell", "findings": []}
            )
        ]
    )
    # the first group holds docs/new.md (the diff is in path order)
    out = run(
        remote, tmp_path, db_session, FakeLlm([done([at(4, "a point", "docs/new.md")]), *[blocked] * large.MAX_GROUPS])
    )
    assert len(out["large"]["groups"]) >= 2
    assert [f["file"] for f in out["findings"]] == ["docs/new.md"]
    assert out["pool"]["stages"] == {"w1": 1}


def test_when_no_group_reviewer_finishes_the_run_fails_rather_than_posting_an_empty_review() -> None:
    rt = pipeline.ReviewRuntime(gh=None, cfg=None, workroot=Path("."))  # type: ignore[arg-type]
    plan = large.make_plan(diff_of(("a.py", 1))).to_json()
    data = {"large": {"plan": plan}, "w1": {"status": "failed", "tolerated": True}}
    with pytest.raises(RuntimeError, match="none of the 1 reviewers"):
        pipeline.large_merge(rt, data)


def test_what_a_reviewer_found_before_it_stopped_is_kept_with_the_finished_ones() -> None:
    rt = pipeline.ReviewRuntime(gh=None, cfg=None, workroot=Path("."))  # type: ignore[arg-type]
    plan = large.make_plan(diff_of(("a.py", 1), ("b.py", 1)), page_chars=60).to_json()
    data = {
        "large": {"plan": plan},
        "w1": {"status": "done", "summary": "one", "findings": [at(1, "first point", "a.py")]},
        "w2": {"status": "blocked", "summary": "two", "findings": [at(1, "second point", "b.py")]},
        "w3": {"status": "failed", "tolerated": True},
    }
    out = pipeline.large_merge(rt, data)
    assert out["pool"]["stages"] == {"w1": 1, "w2": 1}
    assert [f["path"] for f in out["review"]["findings"]] == ["a.py", "b.py"]
    assert "did not finish" in out["review"]["summary"]


def test_a_group_with_several_pages_fetches_them_and_a_finding_on_the_whole_diff_is_accepted(
    remote: Remote, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(large, "PAGE_CHARS", 500)
    monkeypatch.setattr(large, "MAX_GROUPS", 1)
    fetch = llm.LlmResponse(tool_calls=[llm.LlmToolCall(id="p2", name="DiffPage", arguments={"page": 2})])
    fake = FakeLlm([fetch, done([at(13)]), done([at(13)])])
    out = run(remote, tmp_path, db_session, fake)
    # It skipped later pages: asked for those files once, then its ending stands.
    assert "you have not opened them" in str(fake.requests[2].messages[-1]["content"])
    [group] = out["large"]["groups"]
    assert group["pages"] > 1
    assert "[" + str(group["pages"] - 1) + " more pages" in text_of(fake.requests[0])
    assert "<diff_page 2 of" in json.dumps(fake.requests[1].messages)
    assert [f["file"] for f in out["findings"]] == ["src/app.py"]


def test_one_line_longer_than_a_page_is_cut_rather_than_overflowing_it() -> None:
    f = file_diff("min.js", 1)
    f.hunks = "@@ -1,1 +1,1 @@\n+" + "x" * 5000 + "\n+y\n"
    pages = large.render_pages([f], "unified", 1000)
    assert all(len(p) < 1100 for p in pages)
    assert any("[line cut:" in p for p in pages)


def test_passes_do_not_apply_to_a_large_pr(remote: Remote, tmp_path: Path, db_session: Session) -> None:
    fake = FakeLlm([done([at(13)]), done([at(13)])])
    out = run(remote, tmp_path, db_session, fake, passes=2)
    assert len(fake.requests) == 1
    assert out["pool"]["stages"] == {"w1": 1}


def test_a_large_pr_posts_up_to_its_own_comment_limit(remote: Remote, tmp_path: Path, db_session: Session) -> None:
    findings = [
        at(4, "first point"),
        at(10, "second point"),
        at(1, "third point", "tests/test_app.py"),
        at(4, "fourth point", "docs/new.md"),
    ]
    capped = run(remote, tmp_path, db_session, FakeLlm([done(findings)]), large_max_comments=3, max_comments=1)
    assert len(capped["findings"]) == 3
    assert capped["large_max_comments"] == 3
    free = run(remote, tmp_path, db_session, FakeLlm([done(findings)]), large_max_comments=None, max_comments=1)
    assert len(free["findings"]) == 4


def test_a_large_pr_is_skipped_when_large_review_is_off(remote: Remote, tmp_path: Path, db_session: Session) -> None:
    fake = FakeLlm([done([at(13)])])
    out = run(remote, tmp_path, db_session, fake, large_prs=False)
    assert out["findings"] == []
    assert fake.requests == []
    assert out["usage"]["skipped"].startswith("too large to review")


def test_a_diff_beyond_what_could_be_read_is_skipped_with_its_size(
    remote: Remote, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(large, "MAX_LARGE_CHARS", 100)
    fake = FakeLlm([done([at(13)])])
    out = run(remote, tmp_path, db_session, fake)
    assert fake.requests == []
    assert "too large to review: its diff is" in out["usage"]["skipped"]


def test_the_reviewers_are_one_pipeline_stage_each_and_a_small_pr_has_no_large_stages() -> None:

    rt = pipeline.ReviewRuntime(gh=None, cfg=None, workroot=Path("."))  # type: ignore[arg-type]
    names = [st.name for st in pipeline.build_pipeline(rt).stages]
    assert names[:2] == ["context", "review"]
    assert [n for n in names if n.startswith("w")] == [f"w{i}" for i in range(1, large.MAX_GROUPS + 1)]
    assert names[-2:] == ["merge", "post"]
    off = pipeline.ReviewRuntime(gh=None, cfg=None, workroot=Path("."), large_prs=False)  # type: ignore[arg-type]
    assert [st.name for st in pipeline.build_pipeline(off).stages] == ["context", "review", "merge", "post"]


def test_a_stage_for_a_group_the_plan_does_not_have_is_skipped() -> None:
    rt = pipeline.ReviewRuntime(gh=None, cfg=None, workroot=Path("."))  # type: ignore[arg-type]
    stage = pipeline.worker_stage(rt, 5)
    plan = large.make_plan(diff_of(("a.py", 1))).to_json()
    assert stage.skip is not None
    assert stage.skip({"large": {"plan": plan}}) == {"status": "skipped"}
    assert stage.skip({}) == {"status": "skipped"}  # not a large PR at all
    assert pipeline.worker_stage(rt, 1).skip({"large": {"plan": plan}}) is None  # type: ignore[misc]
    assert Scope().paths is None


def test_the_single_reviewer_is_skipped_for_a_large_pr_and_only_then() -> None:
    assert pipeline._not_large({"large": {"plan": {}}}) == {"status": "skipped"}  # pyright: ignore[reportPrivateUsage]
    assert pipeline._not_large({}) is None  # pyright: ignore[reportPrivateUsage]


# --- settings --------------------------------------------------------------------------------------------------------------------


def test_large_review_is_on_by_default_with_no_comment_limit() -> None:
    rt = runtime.make_runtime()
    assert (rt.large_prs, rt.large_max_comments) == (True, None)
    settings.SETTINGS.save({"review_large": "false", "review_large_max_comments": "25"})
    off = runtime.make_runtime()
    assert (off.large_prs, off.large_max_comments) == (False, 25)


def test_the_large_comment_limit_setting_is_a_number_or_none() -> None:
    assert settings._large_max_comments("25") == "25"  # pyright: ignore[reportPrivateUsage]
    assert settings._large_max_comments("None") == "none"  # pyright: ignore[reportPrivateUsage]
    for bad in ("0", "101", "lots"):
        with pytest.raises(ValueError, match="review_large_max_comments"):
            settings._large_max_comments(bad)  # pyright: ignore[reportPrivateUsage]


# --- a push to a pull request that is large --------------------------------------------------------------------------------------


def _round_two(http_server: ScriptedServer, remote: Remote, db: Session, tmp_path: Path, **rt_over: Any) -> Any:
    """A first review of the head, then a push; the second round is the one under test (the limits are lowered between the rounds)."""
    from tests.unit.test_review_followup import APP_ROUND2, _push_commit
    from tests.utils.review_fixtures import read_then_complete, runtime, script_pr

    script_pr(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 1001})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True, **rt_over)
    first = dispatcher.review_pr(db, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])))
    assert first is not None
    assert first.status == "done"
    head2 = _push_commit(remote, APP_ROUND2, "grow")
    remote2 = Remote(path=remote.path, url=remote.url, base=remote.base, main_tip=remote.main_tip, head=head2)
    http_server.routes.clear()
    script_pr(http_server, remote2)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 1002})
    empty = {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}
    http_server.route("POST", "/graphql", {"data": {"repository": {"pullRequest": {"reviewThreads": empty}}}})
    return rt


def test_a_follow_up_over_the_limits_is_split_over_what_changed(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = make_remote(tmp_path)
    monkeypatch.setattr(pipeline, "MAX_REVIEW_LINES", 100_000)
    rt = _round_two(http_server, remote, db_session, tmp_path)
    monkeypatch.setattr(pipeline, "MAX_REVIEW_LINES", 2)
    fake = FakeLlm([done([])])
    second = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert second is not None
    assert second.status == "done"
    assert "reviewer 1 of 1" in fake.requests[0].system
    assert "Follow-up review rules" in fake.requests[0].system
    sent = text_of(fake.requests[0])
    assert "previously reviewed at" in sent  # the group reads the changes since, in its own pages
    assert "<your_files>" in sent
    assert "ratio" in sent  # the second round's new function, not the PR's first-round diff


def test_a_follow_up_over_the_limits_is_skipped_when_large_review_is_off(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = make_remote(tmp_path)
    monkeypatch.setattr(pipeline, "MAX_REVIEW_LINES", 100_000)
    rt = _round_two(http_server, remote, db_session, tmp_path, large_prs=False)
    monkeypatch.setattr(pipeline, "MAX_REVIEW_LINES", 2)
    fake = FakeLlm([done([])])
    second = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert second is not None
    assert second.status == "skipped"
    assert fake.requests == []


# --- mid-size pull requests: under the size limits, over `split_chars` -----------------------------------------------------------


def test_groups_are_cut_by_group_chars_and_paged_by_page_chars() -> None:
    diff = diff_of(*[(f"f{i}.py", 10) for i in range(8)])
    one = large.file_chars(diff.files[0], "unified")
    plan = large.make_plan(diff, group_chars=2 * one + 10)
    assert [len(g.paths) for g in plan.groups] == [2, 2, 2, 2]
    assert all(g.pages == 1 for g in plan.groups)  # a group is far under a page


def test_a_diff_over_split_chars_is_split_between_reviewers_without_extra_passes(
    remote: Remote, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pipeline, "MAX_REVIEW_LINES", 1500)  # the diff is under the size limits
    monkeypatch.setattr(large, "MID_GROUP_CHARS", 150)
    fake = FakeLlm([done([], f"group {i}") for i in range(1, large.MAX_GROUPS + 1)])
    out = run(remote, tmp_path, db_session, fake, passes=2, split_chars=100)
    assert "large" in out
    assert len(out["large"]["groups"]) > 1
    assert "split between reviewers" in out["large"]["why"]
    assert out["split_chars"] == 100
    n = len(out["large"]["groups"])
    assert len(fake.requests) == n  # one reviewer per group, no second pass
    assert out["pool"]["stages"] == {f"w{i}": 0 for i in range(1, n + 1)}


def test_a_diff_under_split_chars_is_read_by_one_reviewer_as_before(
    remote: Remote, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pipeline, "MAX_REVIEW_LINES", 1500)
    fake = FakeLlm([done([at(13)])])
    out = run(remote, tmp_path, db_session, fake, split_chars=10_000_000)
    assert "large" not in out
    assert len(fake.requests) == 1


def test_split_chars_is_off_without_large_review(
    remote: Remote, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pipeline, "MAX_REVIEW_LINES", 1500)
    fake = FakeLlm([done([at(13)])])
    out = run(remote, tmp_path, db_session, fake, split_chars=100, large_prs=False)
    assert "large" not in out
    assert len(fake.requests) == 1


def test_split_chars_setting_and_the_profiles() -> None:
    assert settings._split_chars("0") == "0"  # pyright: ignore[reportPrivateUsage]
    assert settings._split_chars(" 18000 ") == "18000"  # pyright: ignore[reportPrivateUsage]
    for bad in ("100", "200000", "abc", "-5"):
        with pytest.raises(ValueError, match="review_split_chars"):
            settings._split_chars(bad)  # pyright: ignore[reportPrivateUsage]
    from strataagent.review.profiles import PROFILES

    assert (PROFILES["normal"].split_chars, PROFILES["extended"].split_chars) == (
        0,
        0,
    )  # measured, not adopted: the same recall as two passes


def test_a_mid_size_split_always_has_two_groups_when_there_are_two_files() -> None:
    diff = diff_of(("a.py", 3), ("b.py", 3))
    assert len(large.make_plan(diff, group_chars=10**6).groups) == 1
    assert len(large.make_plan(diff, group_chars=10**6, min_groups=2).groups) == 2
    assert (
        len(large.make_plan(diff_of(("a.py", 3)), group_chars=10**6, min_groups=2).groups) == 1
    )  # one file: nothing to split


def test_a_mid_size_split_posts_under_the_ordinary_comment_limit_not_the_large_one(
    remote: Remote, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pipeline, "MAX_REVIEW_LINES", 1500)
    out = run(remote, tmp_path, db_session, FakeLlm([done([])] * 8), split_chars=100)
    assert out["large"]["why"].startswith("split between reviewers")
    state_large = {"plan": {}, "mid": True}
    assert pipeline._is_large({"large": {"plan": {}}})  # pyright: ignore[reportPrivateUsage]
    assert not pipeline._is_large({"large": state_large})  # pyright: ignore[reportPrivateUsage]
    assert not pipeline._is_large({})  # pyright: ignore[reportPrivateUsage]


def test_the_split_size_on_the_command_line_is_checked_like_the_setting() -> None:
    assert settings.valid_split_chars("0") == 0
    assert settings.valid_split_chars("18000") == 18_000
    for bad in ("-1", "1", "x"):
        with pytest.raises(ValueError, match="review_split_chars"):
            settings.valid_split_chars(bad)
