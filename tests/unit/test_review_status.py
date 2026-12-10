import json
from typing import Any

import pytest
from strata_python.http_server import ScriptedServer

from strataagent.review.status import MARKER, ReviewStatus, Usage, watch_tools
from strataagent.tools import ToolResult, ToolSpec
from tests.utils.review_fixtures import REPO, LocalGitHub


def make(server: ScriptedServer, clock: list[float]) -> ReviewStatus:
    return ReviewStatus(LocalGitHub(server.url, ""), REPO, 7, "a" * 40, "m", clock=lambda: clock[0])


def test_progress_edits_the_existing_comment_at_most_every_twenty_seconds_and_the_end_rewrites_it(
    http_server: ScriptedServer,
) -> None:
    http_server.route("GET", "/user", {"login": "bot"})
    http_server.route(
        "GET",
        f"/repos/{REPO}/issues/7/comments",
        [{"id": 41, "user": {"login": "bot", "type": "User"}, "body": f"{MARKER}\nold", "created_at": ""}],
    )
    http_server.route("PATCH", f"/repos/{REPO}/issues/comments/41", {"id": 41})
    http_server.route("POST", f"/repos/{REPO}/issues/7/reactions", {"id": 1})
    http_server.route(
        "GET",
        f"/repos/{REPO}/issues/7/reactions",
        [{"id": 5, "user": {"login": "bot"}}, {"id": 6, "user": {"login": "x"}}],
    )
    http_server.route("DELETE", f"/repos/{REPO}/issues/7/reactions/5", {})
    clock = [100.0]
    st = make(http_server, clock)
    st.start()
    st.tool_used("ReadFile", {"path": "src/app.py"})  # too soon after the start
    clock[0] += 25
    st.tool_used("Grep", {"pattern": "average"})
    st.finish("done", "posted", 2, 2)
    patches = [r.body.decode() for r in http_server.requests if r.method == "PATCH"]
    assert len(patches) == 3  # the first write found the comment; the progress edit and the outcome are single edits
    assert "2 tool calls so far" in patches[1]
    assert "Latest: Grep average" in patches[1]
    assert "2 comments posted" in patches[2]
    assert [r.path for r in http_server.requests if r.method == "DELETE"] == [f"/repos/{REPO}/issues/7/reactions/5"]


def test_the_outcome_wording_for_each_ending(http_server: ScriptedServer) -> None:
    http_server.route("GET", "/user", {"login": "bot"})
    http_server.route("GET", f"/repos/{REPO}/issues/7/comments", [])
    http_server.route("POST", f"/repos/{REPO}/issues/7/comments", {"id": 1})
    http_server.route("PATCH", f"/repos/{REPO}/issues/comments/1", {"id": 1})
    http_server.route("GET", f"/repos/{REPO}/issues/7/reactions", [])
    st = make(http_server, [0.0])
    for args, want in (
        (("done", "clean", 0, 0), "nothing to post."),
        (("done", "all_held", 2, 0), "2 finding(s) held back"),
        (("skipped", "a draft", 0, 0), "Not reviewed"),
        (("failed", '{"failure_kind": "infra_failure"}', 0, 0), "will be tried again"),
    ):
        st.finish(*args)
        assert want in [r.body.decode() for r in http_server.requests if r.method in ("POST", "PATCH")][-1]


def test_watched_tools_report_after_they_run() -> None:
    seen: list[tuple[str, Any]] = []

    class Spy:
        def tool_used(self, name: str, args: dict[str, Any]) -> None:
            seen.append((name, args))

    spec = ToolSpec(name="ReadFile", description="d", parameters={}, handler=lambda _c, _a: ToolResult(text="ok"))
    [wrapped] = watch_tools([spec], Spy())  # type: ignore[arg-type]
    assert wrapped.handler(None, {"path": "x"}).text == "ok"  # type: ignore[arg-type]
    assert seen == [("ReadFile", {"path": "x"})]


def test_nothing_that_goes_wrong_escapes_the_status(http_server: ScriptedServer) -> None:
    class Broken(LocalGitHub):
        def add_eyes(self, repo: str, number: int) -> None:
            raise OSError("connection reset")

        def upsert_comment(self, repo: str, number: int, marker: str, body: str) -> int:
            raise RuntimeError("anything")

        def remove_eyes(self, repo: str, number: int) -> None:
            raise RuntimeError("anything")

    st = ReviewStatus(Broken(http_server.url, ""), REPO, 7, "a" * 40, "m")
    st.start()
    st.tool_used("ReadFile", {})
    st.finish("done", "posted", 1, 1)  # none of these raises


def test_the_login_comes_from_the_environment_for_a_github_app_token(
    http_server: ScriptedServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STRATA_AGENT_GITHUB_LOGIN", "review-app[bot]")
    assert (
        LocalGitHub(http_server.url, "").whoami() == "review-app[bot]"
    )  # no /user call: an installation token cannot make one
    assert http_server.requests == []
    monkeypatch.delenv("STRATA_AGENT_GITHUB_LOGIN")
    http_server.route("GET", "/user", {"login": "jonathan"})
    assert LocalGitHub(http_server.url, "").whoami() == "jonathan"


def test_an_app_installation_lists_its_repositories_from_the_installation(
    http_server: ScriptedServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STRATA_AGENT_GITHUB_LOGIN", "review-app[bot]")
    http_server.route(
        "GET",
        "/installation/repositories",
        {"total_count": 2, "repositories": [{"full_name": "a/b"}, {"full_name": "a/c"}]},
    )
    assert [r["full_name"] for r in LocalGitHub(http_server.url, "").owned_repos()] == ["a/b", "a/c"]
    monkeypatch.delenv("STRATA_AGENT_GITHUB_LOGIN")
    http_server.route("GET", "/user/repos", [{"full_name": "me/x"}])
    assert [r["full_name"] for r in LocalGitHub(http_server.url, "").owned_repos()] == ["me/x"]


def test_the_installation_listing_pages_until_a_short_page(
    http_server: ScriptedServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STRATA_AGENT_GITHUB_LOGIN", "review-app[bot]")
    page1 = [{"full_name": f"a/r{i}"} for i in range(100)]
    page2 = [{"full_name": "a/last"}]
    http_server.route("GET", "/installation/repositories", {"repositories": page1}, once=True)
    http_server.route("GET", "/installation/repositories", {"repositories": page2})
    got = [r["full_name"] for r in LocalGitHub(http_server.url, "").owned_repos()]
    assert len(got) == 101
    assert got[-1] == "a/last"
    pages = [r.query.get("page") for r in http_server.requests if r.path == "/installation/repositories"]
    assert pages == [["1"], ["2"]] or pages == ["1", "2"]


def test_the_usage_line_gives_each_token_type_the_cost_the_turns_and_the_time() -> None:
    u = Usage(tokens_in=1200, tokens_out=3400, cache_read=250_000, cache_write=18_000, cost_usd=0.01234, turns=9)
    assert u.line(252) == (
        "Tokens: 1,200 input (250,000 cache read, 18,000 cache write) · 3,400 output — $0.0123 — 9 turns — 4 min 12 s"
    )
    assert Usage(cost_usd=1.5, turns=1).line(7).endswith("$1.50 — 1 turn — 7 s")
    assert "cost not reported" in Usage(turns=1).line(1)
    assert Usage(turns=2, models="muse-ember-1.1").line(0).endswith("0 s — muse-ember-1.1")


def test_finish_adds_the_usage_line_with_the_time_since_start_only_when_the_model_ran(
    http_server: ScriptedServer,
) -> None:
    http_server.route("GET", "/user", {"login": "bot"})
    http_server.route("GET", f"/repos/{REPO}/issues/7/comments", [])
    http_server.route("POST", f"/repos/{REPO}/issues/7/comments", {"id": 1})
    http_server.route("PATCH", f"/repos/{REPO}/issues/comments/1", {"id": 1})
    http_server.route("POST", f"/repos/{REPO}/issues/7/reactions", {"id": 1})
    http_server.route("GET", f"/repos/{REPO}/issues/7/reactions", [])
    clock = [1000.0]
    st = make(http_server, clock)
    st.start()
    clock[0] += 75
    st.finish("done", "posted", 1, 1, Usage(tokens_in=10, turns=3))
    last = json.loads([r for r in http_server.requests if r.method in ("POST", "PATCH")][-1].body)["body"]
    assert last.endswith("3 turns — 1 min 15 s")  # the duration is from start(), not from the clock's own zero
    st.finish("done", "posted", 1, 1, Usage())  # the model never ran: no line
    assert (
        "Tokens" not in json.loads([r for r in http_server.requests if r.method in ("POST", "PATCH")][-1].body)["body"]
    )
    fresh = make(http_server, clock)  # finish() without start(): a line, but no invented duration
    fresh.finish("done", "posted", 1, 1, Usage(turns=1))
    assert json.loads([r for r in http_server.requests if r.method in ("POST", "PATCH")][-1].body)["body"].endswith(
        "1 turn"
    )


def test_the_cost_shows_what_was_charged_and_what_it_is_at_the_list_price_when_they_differ() -> None:
    free = Usage(turns=2, cost_usd=0.0, list_cost_usd=0.0213).line(5)
    assert "$0.0000 charged, $0.0213 at list price" in free
    same = Usage(turns=2, cost_usd=0.05, list_cost_usd=0.05).line(5)
    assert "$0.0500" in same
    assert "charged" not in same
    assert "$0.0500" in Usage(turns=2, cost_usd=0.05).line(5)  # no list price given: the one figure
    assert "cost not reported" in Usage(turns=2).line(5)


def test_costs_that_differ_by_less_than_a_cent_are_not_shown_as_equal() -> None:
    line = Usage(turns=1, cost_usd=0.100, list_cost_usd=0.104).line(1)
    assert "$0.100000 charged, $0.104000 at list price" in line


def test_followup_status_comment_reports_mode_progress_and_outcomes(http_server: ScriptedServer) -> None:
    http_server.route("GET", "/user", {"login": "bot"})
    http_server.route("GET", f"/repos/{REPO}/issues/7/comments", [])
    http_server.route("POST", f"/repos/{REPO}/issues/7/comments", {"id": 1})
    http_server.route("PATCH", f"/repos/{REPO}/issues/comments/1", {"id": 1})
    http_server.route("POST", f"/repos/{REPO}/issues/7/reactions", {"id": 1})
    http_server.route("GET", f"/repos/{REPO}/issues/7/reactions", [])
    clock = [100.0]
    st = ReviewStatus(
        LocalGitHub(http_server.url, ""),
        REPO,
        7,
        "b" * 40,
        "m",
        prior_head_sha="a" * 40,
        clock=lambda: clock[0],
    )

    def last_body() -> str:
        return json.loads([r for r in http_server.requests if r.method in ("POST", "PATCH")][-1].body)["body"]

    st.start()
    assert "Follow-up review of `bbbbbbbb` (since `aaaaaaaa`, automated, m)" in last_body()

    st.followup_plan(rebased=False, files=2, added=15, removed=4, threads_replied=1, threads_changed=1)
    plan_body = last_body()
    assert "incremental diff `aaaaaaaa..bbbbbbbb` (2 files, +15/-4)" in plan_body
    assert "reconciling 2 open threads (1 replied, 1 code changed)" in plan_body

    clock[0] += 25
    st.tool_used("ReadFile", {"path": "src/app.py"})
    assert (
        "Follow-up review of `bbbbbbbb` (incremental from `aaaaaaaa`, automated, m). 1 tool calls so far."
        in last_body()
    )

    st.finish("done", "posted", 1, 1, threads_resolved=1)
    assert (
        "Follow-up review of `bbbbbbbb` (incremental from `aaaaaaaa`, automated, m): 1 comment posted in the review above (1 thread resolved)."
        in last_body()
    )

    st.finish("done", "posted", 0, 0, threads_resolved=2)
    assert "2 threads resolved; no new comments." in last_body()

    st.finish("done", "clean", 0, 0)
    assert "nothing to post." in last_body()

    st.finish("skipped", "no code changes or new replies since last review", 0, 0)
    assert (
        "No follow-up review of `bbbbbbbb` (since `aaaaaaaa`, automated): no code changes or new replies since last review."
        in last_body()
    )

    st.finish("failed", "infra_failure: timeout", 0, 0)
    assert "The follow-up review of `bbbbbbbb` (since `aaaaaaaa`) did not finish" in last_body()
    assert "It will be tried again." in last_body()

    st.not_reviewing("a draft")
    assert "Not running follow-up review of `bbbbbbbb` (since `aaaaaaaa`, automated): it is a draft" in last_body()


def test_followup_plan_wording_for_rebase_and_thread_replies_only(http_server: ScriptedServer) -> None:
    http_server.route("GET", "/user", {"login": "bot"})
    http_server.route("GET", f"/repos/{REPO}/issues/7/comments", [])
    http_server.route("POST", f"/repos/{REPO}/issues/7/comments", {"id": 1})
    http_server.route("PATCH", f"/repos/{REPO}/issues/comments/1", {"id": 1})
    http_server.route("GET", f"/repos/{REPO}/issues/7/reactions", [])
    st = ReviewStatus(LocalGitHub(http_server.url, ""), REPO, 7, "b" * 40, "m")

    def last_body() -> str:
        return json.loads([r for r in http_server.requests if r.method in ("POST", "PATCH")][-1].body)["body"]

    st.followup_plan(rebased=True, files=5, added=0, removed=0, prior_head_sha="a" * 40)
    assert "full diff after rebase/force-push since `aaaaaaaa` (5 files); no open threads to reconcile." in last_body()

    st.followup_plan(rebased=False, files=0, added=0, removed=0, threads_replied=1)
    assert "no code changes since `aaaaaaaa`; reconciling 1 open thread (1 replied)." in last_body()
    st.finish("done", "posted", 0, 0, threads_replied=1)
    assert (
        "Follow-up review of `bbbbbbbb` (thread replies since `aaaaaaaa`, automated, m): 1 thread reply; no new comments."
        in last_body()
    )


def test_followup_posts_a_new_comment_leaving_the_prior_review_comment_intact(http_server: ScriptedServer) -> None:
    http_server.route("GET", "/user", {"login": "bot"})
    http_server.route(
        "GET",
        f"/repos/{REPO}/issues/7/comments",
        [
            {
                "id": 41,
                "user": {"login": "bot", "type": "User"},
                "body": f"{MARKER}\nReviewed `aaaaaaaa` (automated, m): 2 comments posted.",
                "created_at": "",
            }
        ],
        once=True,
    )
    http_server.route("POST", f"/repos/{REPO}/issues/7/comments", {"id": 99})
    http_server.route("PATCH", f"/repos/{REPO}/issues/comments/99", {"id": 99})
    http_server.route("POST", f"/repos/{REPO}/issues/7/reactions", {"id": 1})
    http_server.route("GET", f"/repos/{REPO}/issues/7/reactions", [])

    st = ReviewStatus(LocalGitHub(http_server.url, ""), REPO, 7, "b" * 40, "m", prior_head_sha="a" * 40)
    st.start()
    st.finish("done", "clean", 0, 0)

    # Initial comment #41 was never touched; a new comment #99 was POSTed and then PATCHed on finish.
    assert [r.path for r in http_server.requests if r.method == "POST" and r.path.endswith("/comments")] == [
        f"/repos/{REPO}/issues/7/comments"
    ]
    assert [r.path for r in http_server.requests if r.method == "PATCH"] == [f"/repos/{REPO}/issues/comments/99"]
    posted_body = json.loads(
        next(r for r in http_server.requests if r.method == "POST" and r.path.endswith("/comments")).body
    )["body"]
    assert posted_body.startswith(f"{MARKER}\n<!-- strata-agent-review-head:bbbbbbbb -->\n")

    # A retry of the same follow-up head updates comment #99 in place rather than posting another comment.
    http_server.route(
        "GET",
        f"/repos/{REPO}/issues/7/comments",
        [
            {
                "id": 41,
                "user": {"login": "bot", "type": "User"},
                "body": f"{MARKER}\nReviewed `aaaaaaaa`",
                "created_at": "",
            },
            {"id": 99, "user": {"login": "bot", "type": "User"}, "body": posted_body, "created_at": ""},
        ],
    )
    retry = ReviewStatus(LocalGitHub(http_server.url, ""), REPO, 7, "b" * 40, "m", prior_head_sha="a" * 40)
    retry.start()
    assert [r.path for r in http_server.requests if r.method == "POST" and r.path.endswith("/comments")] == [
        f"/repos/{REPO}/issues/7/comments"
    ]
    assert [r.path for r in http_server.requests if r.method == "PATCH"] == [
        f"/repos/{REPO}/issues/comments/99",
        f"/repos/{REPO}/issues/comments/99",
    ]
