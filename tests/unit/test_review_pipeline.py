import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.http_server import ScriptedServer

from strataagent import llm
from strataagent.models import AgentRun, PrReview, RunEvent
from strataagent.review import dispatcher, pipeline, runbox
from strataagent.review.config import CheckSpec, RepoConfig, ReviewConfig
from tests.unit.test_engine import FakeLlm
from tests.utils.gitfixtures import Remote, make_remote
from tests.utils.review_fixtures import FINDING, REPO, pr_json, read_then_complete, runtime, script_pr, script_status


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    return make_remote(tmp_path)


def posts(server: ScriptedServer) -> list[Any]:
    return [
        r for r in server.requests if r.method == "POST" and r.path.endswith("/reviews")
    ]  # not the status calls (reaction, comment)


def test_a_review_is_posted_on_the_head_it_read(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 5_000_000_000, "state": "COMMENTED"})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    fake = FakeLlm(read_then_complete([FINDING]))

    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)

    assert row is not None
    assert (row.status, row.findings_total, row.findings_posted, row.github_review_id) == ("done", 1, 1, 5_000_000_000)
    sent = posts(http_server)[0].json()
    assert sent["commit_id"] == remote.head
    assert sent["event"] == "COMMENT"
    assert sent["body"].startswith("_Automated review by strata-agent (test-model) of " + remote.head[:8])
    assert sent["comments"][0]["path"] == "src/app.py"
    assert sent["comments"][0]["line"] == 13
    assert "average divides by zero" in sent["comments"][0]["body"]
    # The model saw the diff the harness built, with numbered lines, and the exact head SHA.
    first = fake.requests[0]
    assert f"Head SHA: {remote.head}" in first.messages[0]["content"]
    assert "    13 +    return total(items) / len(items)" in first.messages[0]["content"]
    assert "You review one GitHub pull request" in first.system
    assert [t["function"]["name"] for t in first.tools] == [
        "ReadFile",
        "Grep",
        "Definition",
        "Outline",
        "ListFiles",
        "History",
        "FileDiff",
        "Read",
        "Dependency",
        *(["RunCode"] if runbox.available() else []),  # offered to every review where the box can set its limits
        "Complete",
    ]
    assert not (rt.workroot / f"octo_app-7-{remote.head[:12]}").exists()  # the checkout is removed


def test_without_post_the_review_is_recorded_and_nothing_is_sent(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    rt = runtime(http_server, remote, tmp_path, post_reviews=False)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert row is not None
    assert (row.status, row.detail, row.findings_posted) == ("done", "dry_run", 0)
    assert posts(http_server) == []


def test_a_clean_review_posts_its_summary_unless_switched_off(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 1})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])))
    assert row is not None
    assert (row.status, row.detail, row.findings_total) == ("done", "clean", 0)
    assert posts(http_server) == []
    loud = runtime(http_server, remote, tmp_path, post_reviews=True, post_clean=True)
    assert pipeline.ReviewRuntime.__dataclass_fields__["post_clean"].default is True  # production default
    # Asked again on the same head, the review is a second look at it: it reads the PR's threads (there are none) like any follow-up.
    empty = {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}
    http_server.route("POST", "/graphql", {"data": {"repository": {"pullRequest": {"reviewThreads": empty}}}})
    again = dispatcher.review_pr(db_session, loud, REPO, 7, llm_client=FakeLlm(read_then_complete([])), force=True)
    assert again is not None
    assert again.detail == "posted"
    assert len(posts(http_server)) == 1
    assert "No findings." in str(posts(http_server)[0].body)


def test_a_finding_that_repeats_an_existing_comment_is_held_back(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    existing = {
        "id": 1,
        "user": {"login": "coderabbitai[bot]", "type": "Bot"},
        "path": "src/app.py",
        "line": 12,
        "body": "average will raise ZeroDivisionError when the list is empty (len(items) is zero).",
    }
    script_pr(http_server, remote, comments=[existing])
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert row is not None
    assert (row.detail, row.findings_total, row.findings_posted) == ("all_held", 1, 0)
    assert posts(http_server) == []


def test_the_review_is_not_posted_if_the_head_moved_while_it_ran(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    for _ in range(2):  # the dispatcher and the context stage see the head
        http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote), once=True)
    pushed = pr_json(remote, head={"sha": "f" * 40, "ref": "pr", "repo": {"full_name": REPO}})
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pushed)  # the post stage sees a push
    http_server.route("GET", f"/repos/{REPO}/pulls/7/files", [{"filename": "src/app.py", "status": "modified"}])
    http_server.route("GET", f"/repos/{REPO}/pulls/7/comments", [])
    http_server.route("GET", f"/repos/{REPO}/issues/7/comments", [])
    http_server.route("GET", f"/repos/{REPO}/pulls/7/reviews", [])
    script_status(http_server)
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert row is not None
    assert row.status == "stale"
    assert row.detail == f"PR is now open at {'f' * 8}"  # says which head took over, not just "stale"
    assert posts(http_server) == []


def test_a_refused_line_comment_falls_back_to_the_review_body(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"message": "Unprocessable"}, status=422, once=True)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 9})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert row is not None
    assert row.github_review_id == 9
    second = posts(http_server)[1].json()
    assert second["comments"] == []
    assert "average divides by zero" in second["body"]


def test_the_gate_sends_a_badly_anchored_finding_back_to_the_model(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    off_diff = {**FINDING, "path": "other.txt"}
    responses = read_then_complete([off_diff])
    responses.append(read_then_complete([FINDING])[1])
    fake = FakeLlm(responses)
    rt = runtime(http_server, remote, tmp_path)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert row is not None
    assert row.status == "done"
    assert row.findings_total == 1
    refusal = json.dumps(fake.requests[2].messages)
    assert "is not a changed file" in refusal


def test_checks_come_from_the_config_and_run_on_a_scratch_copy(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    cfg = ReviewConfig(
        require_isolation=False,
        repos={
            REPO: RepoConfig(
                conventions="Docstrings say why.",
                checks={"compile": CheckSpec(argv=["python3", "-m", "compileall", "-q", "src"])},
            )
        },
    )
    responses: list[llm.LlmResponse | Exception] = [
        llm.LlmResponse(tool_calls=[llm.LlmToolCall(id="c0", name="RunCheck", arguments={"name": "compile"})]),
        *read_then_complete([])[1:],
    ]
    fake = FakeLlm(responses)
    row = dispatcher.review_pr(db_session, runtime(http_server, remote, tmp_path, cfg=cfg), REPO, 7, llm_client=fake)
    assert row is not None
    assert row.status == "done"
    assert "RunCheck" in [t["function"]["name"] for t in fake.requests[0].tools]
    assert "compile: python3 -m compileall -q src" in fake.requests[0].messages[0]["content"]
    assert "Docstrings say why." in fake.requests[0].messages[0]["content"]
    assert f"check compile at {remote.head[:8]}: exit 0" in json.dumps(fake.requests[1].messages)


def test_a_model_failure_is_recorded_and_the_checkout_removed(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    rt = runtime(http_server, remote, tmp_path)
    fake = FakeLlm([llm.LlmError("provider down")])
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert row is not None
    assert row.status == "failed"
    assert "provider down" in row.detail
    assert not list(rt.workroot.glob("*"))
    assert db_session.get(PrReview, row.id) is row


def test_review_stage_lifts_the_default_token_limits(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    rt = runtime(http_server, remote, tmp_path)
    spec = pipeline.review_stage(rt).build_spec({"envelope": "x", "repo": REPO, "number": 1, "head_sha": remote.head})
    assert spec.max_tokens == 16_384  # the engine default of 2048 ended turns with no tool call
    assert spec.budgets.max_tokens_in == max(
        3_000_000, spec.budgets.max_turns * pipeline.REVIEW_INPUT_TOKENS_PER_TURN
    )  # the default 500k stopped a large PR at 20 calls
    long = pipeline.review_stage(rt, turns=lambda _d: 100).build_spec(
        {"envelope": "x", "repo": REPO, "number": 1, "head_sha": remote.head}
    )
    assert (
        long.budgets.max_tokens_in == 100 * pipeline.REVIEW_INPUT_TOKENS_PER_TURN
    )  # grows with the turns a large PR's reviewer may take


def test_a_dry_run_of_a_closed_pr_is_done_not_stale(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    """The back-test reviews merged PRs: the head did not move, so the row must not say it did."""
    http_server.route(
        "GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, state="closed", merged_at="2026-12-01T00:00:00Z")
    )
    http_server.route("GET", f"/repos/{REPO}/pulls/7/comments", [])
    http_server.route("GET", f"/repos/{REPO}/issues/7/comments", [])
    http_server.route("GET", f"/repos/{REPO}/pulls/7/reviews", [])
    rt = runtime(http_server, remote, tmp_path, post_reviews=False)
    row = dispatcher.review_pr(
        db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])), allow_closed=True
    )
    assert row is not None
    assert (row.status, row.detail, row.findings_total) == ("done", "dry_run", 1)
    assert not posts(http_server)


def test_the_pr_shows_a_status_comment_and_an_eyes_reaction_while_it_is_reviewed(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 9})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    turns = read_then_complete([FINDING])
    for turn in turns:  # what the model reports for each turn: the final comment sums it by type
        assert isinstance(turn, llm.LlmResponse)
        turn.resolved_model = "fake-model-1"
        turn.usage = llm.LlmUsage(tokens_in=100, tokens_out=10, cache_read=40, cache_write=5, cost_usd=0.002)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(turns))
    assert row is not None
    assert row.status == "done", row.detail
    assert not rt.statuses  # forgotten once the review ended
    sent = [(r.method, r.path) for r in http_server.requests if r.method in ("POST", "PATCH", "DELETE")]
    assert ("POST", f"/repos/{REPO}/issues/7/reactions") in sent
    bodies = [
        json.loads(r.body)["body"]
        for r in http_server.requests
        if r.method in ("POST", "PATCH") and "/issues/" in r.path and r.path.split("/")[-1] != "reactions"
    ]
    assert "Reviewing" in bodies[0]
    assert "automated, test-model" in bodies[0]
    assert "status" in bodies[0]  # carries the marker the next edit finds it by
    assert ("POST", f"/repos/{REPO}/pulls/7/reviews") in sent
    assert "Reviewed" in bodies[-1]
    assert "posted in the review above" in bodies[-1]
    assert "Tokens: " in bodies[-1]  # input, cache read, cache write, output, cost, turns, duration
    assert "200 input (80 cache read, 10 cache write) · 20 output — $0.0040 — 2 turns" in bodies[-1]
    assert "fake-model-1" in bodies[-1]


def test_a_failing_status_call_never_fails_the_review(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 9})
    http_server.route("POST", f"/repos/{REPO}/issues/7/reactions", {"message": "nope"}, status=403)
    http_server.route("POST", f"/repos/{REPO}/issues/7/comments", {"message": "nope"}, status=403)
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert row is not None
    assert row.status == "done"
    assert row.findings_posted == 1


def test_a_dry_run_leaves_the_pr_alone(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    rt = runtime(http_server, remote, tmp_path)
    dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert [r for r in http_server.requests if r.method != "GET"] == []


def test_the_status_sums_the_pipeline_runs_with_the_list_cost_falling_back_to_the_charge(db_session: Session) -> None:
    import datetime

    from strataagent.models import AgentRun, PipelineRun

    now = datetime.datetime.now(datetime.UTC)
    run = PipelineRun(
        pipeline_name="review", status="done", current_stage=0, state_json="{}", input_json="{}", output_json="{}", created=now, updated=now
    )  # fmt: skip
    db_session.add(run)
    db_session.commit()
    for charged, listed, model in (
        (0.0, 0.02, "muse"),
        (0.01, None, "haiku"),
    ):  # a free-now run, and an older run with no list cost
        db_session.add(
            AgentRun(
                template_name="t", template_version=1, status="done", priority="high", model="m", spec_json="{}",
                state_json="{}", pipeline_run_id=run.id, cost_usd=charged, list_cost_usd=listed, turns=3, tokens_in=100,
                tokens_out=10, cache_read=40, cache_write=5, resolved_model=model, pending_llm_job_id=None,
                parent_run_id=None, stage_name=None,
            )
        )  # fmt: skip
    db_session.commit()
    row = PrReview(repo=REPO, number=1, head_sha="h", status="done", created=now, updated=now, pipeline_run_id=run.id)
    usage = dispatcher._usage(db_session, row)  # pyright: ignore[reportPrivateUsage]
    assert usage is not None
    assert (usage.tokens_in, usage.tokens_out, usage.cache_read, usage.cache_write, usage.turns) == (200, 20, 80, 10, 6)
    assert usage.cost_usd == pytest.approx(0.01)
    assert usage.list_cost_usd == pytest.approx(0.03)  # 0.02 listed, and 0.01 charged for the run with no list cost
    assert usage.models == "haiku, muse"


def _retry_runtime(http_server: ScriptedServer, remote: Remote, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    waits: list[float] = []
    monkeypatch.setattr(pipeline, "_sleep", waits.append)
    return runtime(http_server, remote, tmp_path, post_reviews=True), waits


def test_a_review_post_that_gets_a_500_is_asked_again(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rt, waits = _retry_runtime(http_server, remote, tmp_path, monkeypatch)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"message": "boom"}, status=500, once=True)
    http_server.route("GET", f"/repos/{REPO}/pulls/7/reviews", [])
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 9})
    review = pipeline.post_review_retrying(rt, REPO, 7, head=remote.head, body="b", comments=[])
    assert review.id == 9
    assert waits == [pipeline.POST_RETRY_WAITS_S[0]]


def test_a_500_that_made_the_review_after_all_does_not_post_a_second(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rt, _ = _retry_runtime(http_server, remote, tmp_path, monkeypatch)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"message": "boom"}, status=500)
    made = {
        "id": 4,
        "user": {"login": "bot", "type": "Bot"},
        "state": "COMMENTED",
        "body": "b",
        "commit_id": remote.head,
    }
    http_server.route("GET", f"/repos/{REPO}/pulls/7/reviews", [made])
    review = pipeline.post_review_retrying(rt, REPO, 7, head=remote.head, body="b", comments=[])
    assert review.id == 4
    assert len([r for r in http_server.requests if r.method == "POST"]) == 1


def test_a_rate_limited_post_waits_but_a_refusal_does_not(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from strata_python.http import HttpError

    rt, waits = _retry_runtime(http_server, remote, tmp_path, monkeypatch)
    http_server.route("GET", f"/repos/{REPO}/pulls/7/reviews", [])
    http_server.route(
        "POST", f"/repos/{REPO}/pulls/7/reviews", {"message": "API rate limit exceeded"}, status=403, once=True
    )
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 3}, once=True)
    assert pipeline.post_review_retrying(rt, REPO, 7, head=remote.head, body="b").id == 3
    assert len(waits) == 1
    http_server.route("POST", f"/repos/{REPO}/pulls/8/reviews", {"message": "Unprocessable"}, status=422)
    with pytest.raises(HttpError):
        pipeline.post_review_retrying(rt, REPO, 8, head=remote.head, body="b")
    assert len(waits) == 1  # a 422 is not asked again
    http_server.route("POST", f"/repos/{REPO}/pulls/9/reviews", {"message": "boom"}, status=500)
    http_server.route("GET", f"/repos/{REPO}/pulls/9/reviews", [])
    with pytest.raises(HttpError):
        pipeline.post_review_retrying(rt, REPO, 9, head=remote.head, body="b")
    assert len(waits) == 1 + len(pipeline.POST_RETRY_WAITS_S)  # it gives up after the allowed waits


def test_the_post_result_carries_the_posted_findings_as_check_annotations(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 9})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert row is not None
    [note] = dispatcher._result(db_session, row)["annotations"]  # pyright: ignore[reportPrivateUsage]
    assert note["path"] == FINDING["path"]
    assert note["start_line"] == FINDING["line"]
    assert (
        note["annotation_level"] == "warning"
    )  # FINDING is a major finding: blocker is failure, major warning, minor notice
    assert note["title"] == FINDING["title"]


def test_annotation_text_passes_the_same_outbound_check_as_the_review(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 9})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    finding = {
        **FINDING,
        "title": "Ping @outsider here",
        "body": FINDING["body"] + " Closes #99 and @outsider should look.",
    }
    rt.gh.checks_off = False
    http_server.route("GET", f"/repos/{REPO}/commits/{remote.head}/check-runs", {"check_runs": []})
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 3})
    http_server.route("PATCH", f"/repos/{REPO}/check-runs/3", {"id": 3})
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([finding])))
    assert row is not None
    [note] = dispatcher._result(db_session, row)["annotations"]  # pyright: ignore[reportPrivateUsage]
    assert "@outsider" not in note["title"]  # the mention is broken, as in the review comment
    assert "@outsider" not in note["message"]
    assert "Closes #99" not in note["message"]  # and the closing keyword
    # Each delivery that was rewritten is recorded by rule and count, never by the text.
    events = rewrites(db_session)
    assert events["review"]["closing_keyword"] == 1
    assert events["review"]["disclosure"] == 1
    assert events["check_run"] == {"mention": 2, "closing_keyword": 1}
    assert "outsider" not in json.dumps(events)


def test_the_details_link_is_the_review_agents_run_page_in_the_check_and_the_comment(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    from strataagent.models import AgentRun

    script_pr(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 9})
    http_server.route("GET", f"/repos/{REPO}/commits/{remote.head}/check-runs", {"check_runs": []})
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 31})
    http_server.route("PATCH", f"/repos/{REPO}/check-runs/31", {"id": 31})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    rt.gh.checks_off = False
    rt.details_url = (
        "https://omarchy.example/strata-agent"  # as settings.review_details_url puts it in before the review
    )
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert row is not None
    url = dispatcher._details_url(db_session, rt, row)  # pyright: ignore[reportPrivateUsage]
    assert url.startswith("https://omarchy.example/strata-agent/runs/")
    assert db_session.get_one(AgentRun, int(url.rsplit("/", 1)[1])).pipeline_run_id == row.pipeline_run_id
    checks = [json.loads(r.body) for r in http_server.requests if "/check-runs" in r.path and r.method == "PATCH"]
    assert checks[-1]["details_url"] == url  # the started check run is completed with the link
    comments = [
        json.loads(r.body)["body"]
        for r in http_server.requests
        if r.method in ("POST", "PATCH") and "/issues/" in r.path and not r.path.endswith("/reactions")
    ]
    assert f"({url})" in comments[-1]
    rt.details_url = ""
    assert dispatcher._details_url(db_session, rt, row) == ""  # pyright: ignore[reportPrivateUsage]


def test_a_tool_with_no_share_is_withheld_and_the_run_records_the_draw(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    rt = runtime(http_server, remote, tmp_path, post_reviews=False, tool_shares={"History": 0, "Grep": 100})
    fake = FakeLlm(read_then_complete([FINDING]))
    assert dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake) is not None
    names = [t["function"]["name"] for t in fake.requests[0].tools]
    assert "History" not in names
    assert {"ReadFile", "Grep", "Complete"} <= set(names)
    assert names[-1] == "Complete"
    assert "History gives" not in fake.requests[0].system  # a withheld tool's note is not in the prompt


def test_report_problem_is_withheld_from_a_review_unless_its_share_draws_it(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    fake = FakeLlm(read_then_complete([FINDING]))
    rt = runtime(http_server, remote, tmp_path, post_reviews=False)
    assert dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake) is not None
    assert "ReportProblem" not in [t["function"]["name"] for t in fake.requests[0].tools]
    assert "ReportProblem files a problem" not in fake.requests[0].system


def test_report_problem_is_offered_with_its_note_to_a_review_its_share_draws(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    fake = FakeLlm(read_then_complete([FINDING]))
    rt = runtime(http_server, remote, tmp_path, post_reviews=False, tool_shares={"ReportProblem": 100})
    assert dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake) is not None
    names = [t["function"]["name"] for t in fake.requests[0].tools]
    assert "ReportProblem" in names
    assert names[-1] == "Complete"
    assert "ReportProblem files a problem" in fake.requests[0].system


def rewrites(db_session: Session) -> dict[str, dict[str, int]]:
    """The `outbound_rewrite` events written, by delivery."""
    rows = db_session.scalars(select(RunEvent).where(RunEvent.kind == "outbound_rewrite").order_by(RunEvent.id))
    return {p["delivery"]: p["rules"] for p in (json.loads(r.payload_json) for r in rows)}


def test_a_carried_on_conversation_with_nothing_pushed_keeps_what_it_could_have_been_shown() -> None:
    before = {"TestsNote": True, "CiNote": False}
    data = {"followup": {"resume_run_id": 1, "resume_applies": before}}
    assert pipeline.applies(data, "<scope>\nNo new commits.\n</scope>") == before
    unsaid = {"followup": {"resume_run_id": 1, "resume_applies": None}}  # an earlier run that recorded nothing
    assert pipeline.applies(unsaid, "<scope>\nNo new commits.\n</scope>") is None
    opening = "<changed_files>\nM .github/workflows/ci.yml (+1 -0)\n</changed_files>"
    assert pipeline.applies(data, opening) == {"TestsNote": False, "CiNote": True}


def test_a_run_records_what_it_could_be_shown_and_a_review_with_no_run_uses_an_earlier_one(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    script_pr(http_server, remote)
    rt = runtime(http_server, remote, tmp_path, post_reviews=False)
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert row is not None
    run = db_session.scalars(select(AgentRun).where(AgentRun.pipeline_run_id == row.pipeline_run_id)).one()
    assert json.loads(run.spec_json)["context"]["tool_applies"] == {
        "TestsNote": True,
        "CiNote": False,
    }  # the PR adds a test
    assert pipeline.rewrite_run(db_session, REPO, 7, row.pipeline_run_id) == run.id
    assert pipeline.rewrite_run(db_session, REPO, 7, None) == run.id  # a pass-through: no run of its own
    assert pipeline.rewrite_run(db_session, REPO, 8, None) is None
