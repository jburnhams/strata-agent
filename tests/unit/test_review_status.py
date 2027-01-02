import json
from typing import Any

import pytest
from strata_python.http_server import ScriptedServer

from strataagent.acp_agents import reviewer_label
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
        (
            ("stale", "PR is now open at 2283889", 0, 0),
            "PR is now open at 2283889. The newer head is reviewed by the next poll",
        ),
        (("stale", "PR is now closed at 2283889", 0, 0), "PR is now closed at 2283889."),
        (("stale", "stale", 0, 0), "the PR moved on."),
        (("failed", '{"failure_kind": "infra_failure"}', 0, 0), "will be tried again"),
    ):
        st.finish(*args)
        assert want in [r.body.decode() for r in http_server.requests if r.method in ("POST", "PATCH")][-1]


def test_watched_tools_report_after_they_run() -> None:
    seen: list[tuple[str, Any]] = []

    class Spy:
        def tool_used(self, name: str, args: dict[str, Any], run_id: int = 0) -> None:
            seen.append((name, args))

    spec = ToolSpec(
        name="ReadFile", description="d", parameters={}, handler=lambda _c, _a: ToolResult(text="ok"), note_repeats=True
    )
    [wrapped] = watch_tools([spec], Spy())  # type: ignore[arg-type]
    assert wrapped.handler(None, {"path": "x"}).text == "ok"  # type: ignore[arg-type]
    assert seen == [("ReadFile", {"path": "x"})]
    assert wrapped.note_repeats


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
    assert "3 turns — 1 min 15 s" in last  # the duration is from start(), not from the clock's own zero
    st.finish("done", "posted", 1, 1, Usage())  # the model never ran: no line
    assert (
        "Tokens" not in json.loads([r for r in http_server.requests if r.method in ("POST", "PATCH")][-1].body)["body"]
    )
    fresh = make(http_server, clock)  # finish() without start(): a line, but no invented duration
    fresh.finish("done", "posted", 1, 1, Usage(turns=1))
    last = json.loads([r for r in http_server.requests if r.method in ("POST", "PATCH")][-1].body)["body"]
    assert last.split("\n\n<sub>Updated")[0].endswith("1 turn")  # no duration: start() never ran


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


def _checks(server: ScriptedServer) -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (r.method, r.path, json.loads(r.body)) for r in server.requests if "/check-runs" in r.path and r.method != "GET"
    ]


def _script_comment_calls(server: ScriptedServer) -> None:
    server.route("GET", "/user", {"login": "bot"})
    server.route("GET", f"/repos/{REPO}/issues/7/comments", [])
    server.route("POST", f"/repos/{REPO}/issues/7/comments", {"id": 1})
    server.route("PATCH", f"/repos/{REPO}/issues/comments/1", {"id": 1})
    server.route("POST", f"/repos/{REPO}/issues/7/reactions", {"id": 1})
    server.route("GET", f"/repos/{REPO}/issues/7/reactions", [])
    server.route(
        "GET", f"/repos/{REPO}/commits/{'a' * 40}/check-runs", {"check_runs": []}
    )  # no stopped attempt to close


def test_a_review_shows_on_the_checks_tab_from_start_to_outcome(http_server: ScriptedServer) -> None:
    _script_comment_calls(http_server)
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 77})
    http_server.route("PATCH", f"/repos/{REPO}/check-runs/77", {"id": 77})
    clock = [0.0]
    st = make(http_server, clock)
    st.gh.checks_off = False
    st.start()
    clock[0] += 25
    st.tool_used("ReadFile", {"path": "src/app.py"})
    note = {
        "path": "src/app.py",
        "start_line": 3,
        "end_line": 3,
        "annotation_level": "warning",
        "title": "t",
        "message": "m",
    }
    st.finish("done", "posted", 1, 1, Usage(turns=2), result={"body": "the review body", "annotations": [note]})
    runs = _checks(http_server)
    assert [(m, p.rsplit("/", 1)[-1]) for m, p, _ in runs] == [("POST", "check-runs"), ("PATCH", "77"), ("PATCH", "77")]
    created, progress, done = (r[2] for r in runs)
    assert (created["name"], created["head_sha"], created["status"]) == ("strata-agent review", "a" * 40, "in_progress")
    assert "Latest: ReadFile src/app.py" in progress["output"]["summary"]
    assert (done["status"], done["conclusion"]) == (
        "completed",
        "neutral",
    )  # findings never fail a check: a review is advice
    assert done["output"]["title"] == "1 comment on aaaaaaaa"
    assert done["output"]["text"] == "the review body"
    assert done["output"]["annotations"] == [note]


@pytest.mark.parametrize(
    ("args", "conclusion", "title"),
    [
        (("done", "clean", 0, 0), "success", "Nothing to flag on aaaaaaaa"),
        (
            ("done", "all_held", 2, 0),
            "neutral",
            "2 findings held back on aaaaaaaa",
        ),  # not clean: findings were held back
        (("skipped", "a draft", 0, 0), "skipped", "Not reviewed"),
        (("failed", "infra_failure: {}", 0, 0), "neutral", "Review of aaaaaaaa did not finish"),
    ],
)
def test_the_check_conclusion_for_each_ending(
    http_server: ScriptedServer, args: tuple[Any, ...], conclusion: str, title: str
) -> None:
    _script_comment_calls(http_server)
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 5})
    st = make(http_server, [0.0])
    st.gh.checks_off = False
    st.finish(*args)  # no start(): a completed check run is created in one call
    [(method, _, body)] = _checks(http_server)
    assert method == "POST"
    assert (body["status"], body["conclusion"], body["output"]["title"]) == ("completed", conclusion, title)


def test_a_pr_that_is_not_reviewed_gets_a_skipped_check_run(http_server: ScriptedServer) -> None:
    _script_comment_calls(http_server)
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 5})
    st = make(http_server, [0.0])
    st.gh.checks_off = False
    assert st.not_reviewing("authored by a bot")
    [(_, _, body)] = _checks(http_server)
    assert body["conclusion"] == "skipped"
    assert body["output"]["summary"].startswith("Not reviewing aaaaaaaa: it is authored by a bot.")


def test_a_refused_check_run_is_tried_once_then_left_alone_without_failing_anything(
    http_server: ScriptedServer,
) -> None:
    _script_comment_calls(http_server)
    http_server.route(
        "POST", f"/repos/{REPO}/check-runs", {"message": "Resource not accessible by integration"}, status=403
    )
    st = make(http_server, [0.0])
    st.gh.checks_off = False
    st.start()
    st.finish("done", "clean", 0, 0)
    st.not_reviewing("a draft")
    assert len(_checks(http_server)) == 1  # the 403 switched the check runs off for the rest of the process
    assert st.gh.checks_off
    assert (
        len(
            json.loads(
                [r for r in http_server.requests if r.method in ("POST", "PATCH") and "/issues/" in r.path][-1].body
            )["body"]
        )
        > 0
    )  # the comment still went


def test_a_rate_limit_is_not_taken_for_a_missing_permission_and_creates_are_not_repeated(
    http_server: ScriptedServer,
) -> None:
    _script_comment_calls(http_server)
    http_server.route(
        "POST", f"/repos/{REPO}/check-runs", {"message": "API rate limit exceeded"}, status=403, once=True
    )
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 9})
    clock = [0.0]
    st = make(http_server, clock)
    st.gh.checks_off = False
    st.start()  # the create fails: this is a rate limit, not a permission
    assert not st.gh.checks_off
    clock[0] += 25
    st.tool_used("ReadFile", {"path": "x"})  # no second create while the first may have made the run
    assert len(_checks(http_server)) == 1
    st.finish("done", "clean", 0, 0)  # the outcome is one create that completes the run
    assert [(m, b["status"]) for m, _, b in _checks(http_server)] == [("POST", "in_progress"), ("POST", "completed")]


def test_more_than_fifty_annotations_say_so(http_server: ScriptedServer) -> None:
    _script_comment_calls(http_server)
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 3})
    st = make(http_server, [0.0])
    st.gh.checks_off = False
    notes = [
        {
            "path": "a.py",
            "start_line": i + 1,
            "end_line": i + 1,
            "annotation_level": "notice",
            "title": "t",
            "message": "m",
        }
        for i in range(60)
    ]
    st.finish("done", "posted", 60, 60, result={"annotations": notes})
    [(_, _, body)] = _checks(http_server)
    assert len(body["output"]["annotations"]) == 50
    assert "10 more comments are in the review" in body["output"]["summary"]
    assert body["output"]["summary"].rstrip().endswith("UTC</sub>")  # the stamp stays last when annotations are trimmed


def test_a_finished_check_and_comment_link_to_the_run_page(http_server: ScriptedServer) -> None:
    _script_comment_calls(http_server)
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 6})
    st = make(http_server, [0.0])
    st.gh.checks_off = False
    url = "https://omarchy.example/strata-agent/runs/12"
    st.finish("done", "posted", 1, 1, Usage(turns=2), details_url=url)
    [(_, _, body)] = _checks(http_server)
    assert body["details_url"] == url  # the check's "Details" link
    comment = json.loads(
        [r for r in http_server.requests if r.method in ("POST", "PATCH") and "/issues/" in r.path][-1].body
    )["body"]
    assert f"({url})" in comment
    # No base address, no link: a check run without one is as before.
    http_server.requests.clear()
    st2 = make(http_server, [0.0])
    st2.gh.checks_off = False
    st2.finish("done", "clean", 0, 0)
    assert "details_url" not in _checks(http_server)[0][2]


def test_a_started_check_is_completed_with_the_link_and_a_multi_pass_review_says_so(
    http_server: ScriptedServer,
) -> None:
    _script_comment_calls(http_server)
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 8})
    http_server.route("PATCH", f"/repos/{REPO}/check-runs/8", {"id": 8})
    st = make(http_server, [0.0])
    st.gh.checks_off = False
    st.start()
    url = "https://omarchy.example/strata-agent/runs/3"
    st.finish("done", "posted", 1, 1, Usage(turns=2), details_url=url, detail_passes=3)
    runs = _checks(http_server)
    assert [m for m, _, _ in runs] == ["POST", "PATCH"]
    assert "details_url" not in runs[0][2]  # nothing to link to while it runs
    assert runs[1][2]["details_url"] == url
    comment = json.loads(
        [r for r in http_server.requests if r.method in ("POST", "PATCH") and "/issues/" in r.path][-1].body
    )["body"]
    assert "(the first of 3 passes)" in comment


def test_every_status_write_ends_with_the_time_it_was_made(http_server: ScriptedServer) -> None:
    import datetime

    _script_comment_calls(http_server)
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 4})
    http_server.route("PATCH", f"/repos/{REPO}/check-runs/4", {"id": 4})
    now = [datetime.datetime(2026, 12, 11, 23, 50, 0, tzinfo=datetime.UTC)]
    clock = [0.0]
    st = make(http_server, clock)
    st.gh.checks_off = False
    st.wall = lambda: now[0]
    st.start()
    clock[0] += 25
    now[0] += datetime.timedelta(seconds=25, hours=1)  # a different zone offset is printed as UTC
    st.tool_used("Grep", {"pattern": "x"})
    now[0] += datetime.timedelta(minutes=3)
    st.finish("done", "posted", 1, 1)
    comments = [
        json.loads(r.body)["body"]
        for r in http_server.requests
        if r.method in ("POST", "PATCH") and "/issues/" in r.path and not r.path.endswith("/reactions")
    ]
    assert [c.rsplit("\n", 1)[1] for c in comments] == [
        "<sub>Updated 2026-12-11 23:50:00 UTC</sub>",
        "<sub>Updated 2026-12-12 00:50:25 UTC</sub>",
        "<sub>Updated 2026-12-12 00:53:25 UTC</sub>",
    ]
    summaries = [b["output"]["summary"] for _, _, b in _checks(http_server)]
    assert [x.rsplit("\n", 1)[1] for x in summaries] == [
        c.rsplit("\n", 1)[1] for c in comments
    ]  # the check says the same time


def test_the_live_link_goes_up_with_the_first_tool_call_and_is_on_every_progress_update(
    http_server: ScriptedServer,
) -> None:
    _script_comment_calls(http_server)
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 8})
    http_server.route("PATCH", f"/repos/{REPO}/check-runs/8", {"id": 8})
    clock = [0.0]
    st = ReviewStatus(
        LocalGitHub(http_server.url, ""),
        REPO,
        7,
        "a" * 40,
        "m",
        clock=lambda: clock[0],
        details_base="https://host.example/strata-agent",
    )
    st.gh.checks_off = False
    st.start()
    clock[0] += 1  # well inside the 20 s gap: the first tool call still updates, because it names the run
    st.tool_used("ReadFile", {"path": "x"}, run_id=41)
    clock[0] += 1
    st.tool_used("Grep", {"pattern": "y"}, run_id=41)  # inside the gap and nothing new: no write
    clock[0] += 30
    st.tool_used("Grep", {"pattern": "z"}, run_id=41)
    runs = _checks(http_server)
    assert [(m, b.get("details_url")) for m, _, b in runs] == [
        ("POST", None),  # started: the run does not exist yet
        ("PATCH", "https://host.example/strata-agent/runs/41"),
        ("PATCH", "https://host.example/strata-agent/runs/41"),
    ]
    comments = [
        json.loads(r.body)["body"]
        for r in http_server.requests
        if r.method in ("POST", "PATCH") and "/issues/" in r.path and not r.path.endswith("/reactions")
    ]
    assert "(https://host.example/strata-agent/runs/41)" in comments[1]
    assert "Follow the review" not in comments[0]
    st.finish("done", "posted", 1, 1)  # no link given by the caller: the live one is kept
    assert _checks(http_server)[-1][2]["details_url"] == "https://host.example/strata-agent/runs/41"


def test_without_a_base_address_there_is_no_link(http_server: ScriptedServer) -> None:
    _script_comment_calls(http_server)
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 8})
    http_server.route("PATCH", f"/repos/{REPO}/check-runs/8", {"id": 8})
    st = make(http_server, [0.0])
    st.gh.checks_off = False
    st.start()
    st.tool_used("ReadFile", {"path": "x"}, run_id=41)
    assert all("details_url" not in b for _, _, b in _checks(http_server))


def test_an_earlier_attempt_left_in_progress_is_completed_when_a_new_check_run_is_made(
    http_server: ScriptedServer,
) -> None:
    http_server.route(
        "GET",
        f"/repos/{REPO}/commits/{'a' * 40}/check-runs",
        {
            "check_runs": [
                {"id": 31, "status": "in_progress"},
                {"id": 32, "status": "completed"},
                {"id": 33, "status": "queued"},
            ]
        },
    )
    http_server.route("PATCH", f"/repos/{REPO}/check-runs/31", {"id": 31})
    http_server.route("PATCH", f"/repos/{REPO}/check-runs/33", {"id": 33})
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 40})
    http_server.route("PATCH", f"/repos/{REPO}/check-runs/40", {"id": 40})
    _script_comment_calls(http_server)  # after the routes above: the first route for a path wins
    st = make(http_server, [0.0])
    st.gh.checks_off = False
    st.start()
    st.finish("done", "clean", 0, 0)
    runs = _checks(http_server)
    closed = [
        (p.rsplit("/", 1)[-1], b["conclusion"])
        for m, p, b in runs
        if m == "PATCH" and "conclusion" in b and not p.endswith("/40")
    ]
    assert closed == [("31", "neutral"), ("33", "neutral")]  # the stopped ones, not the completed one
    assert [m for m, p, _ in runs if p.endswith("/check-runs")] == ["POST"]  # then one new run
    assert (
        len([r for r in http_server.requests if r.method == "GET" and "check-runs" in r.path]) == 1
    )  # looked only before the first create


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

    st.finish("failed", "infra_failure: timeout", 0, 0, retry_pending=False)  # the poller's retries are used up
    assert "It will be tried again." not in last_body()
    assert "run it again from the Reviews page" in last_body()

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
    assert posted_body.startswith(f"{MARKER}\n<!-- strata-agent-review-head:" + "b" * 40 + " -->\n")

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


def test_two_heads_that_share_a_short_prefix_do_not_share_a_follow_up_comment() -> None:
    gh = LocalGitHub("http://127.0.0.1:1", "")
    one = ReviewStatus(gh, REPO, 7, "abcdef01" + "1" * 32, "m", prior_head_sha="a" * 40)
    two = ReviewStatus(gh, REPO, 7, "abcdef01" + "2" * 32, "m", prior_head_sha="a" * 40)
    assert one._upsert_marker != two._upsert_marker
    assert one.head_sha in one._upsert_marker


def test_a_rebased_follow_up_does_not_split_its_threads_into_replied_and_code_changed(
    http_server: ScriptedServer,
) -> None:
    http_server.route("GET", "/user", {"login": "bot"})
    http_server.route("GET", f"/repos/{REPO}/issues/7/comments", [])
    http_server.route("POST", f"/repos/{REPO}/issues/7/comments", {"id": 1})
    http_server.route("PATCH", f"/repos/{REPO}/issues/comments/1", {"id": 1})
    st = ReviewStatus(LocalGitHub(http_server.url, ""), REPO, 7, "b" * 40, "m", prior_head_sha="a" * 40)
    st.followup_plan(rebased=True, files=3, added=10, removed=2, threads_replied=0, threads_changed=4)
    body = json.loads([r for r in http_server.requests if r.method in ("POST", "PATCH")][-1].body)["body"]
    assert "reconciling 4 open threads against the rewritten history" in body
    assert "code changed" not in body


def test_a_follow_up_that_ends_before_its_plan_names_the_earlier_head(http_server: ScriptedServer) -> None:
    http_server.route("GET", "/user", {"login": "bot"})
    http_server.route("GET", f"/repos/{REPO}/issues/7/comments", [])
    http_server.route("POST", f"/repos/{REPO}/issues/7/comments", {"id": 1})
    http_server.route("PATCH", f"/repos/{REPO}/issues/comments/1", {"id": 1})
    st = ReviewStatus(LocalGitHub(http_server.url, ""), REPO, 7, "b" * 40, "m", prior_head_sha="a" * 40)
    http_server.route("GET", f"/repos/{REPO}/issues/7/reactions", [])
    st.finish("failed", "head moved", 0, 0)  # no plan was ever published
    body = json.loads([r for r in http_server.requests if r.method in ("POST", "PATCH")][-1].body)["body"]
    assert "since `aaaaaaaa`" in body


def test_a_review_on_a_plan_costs_nothing():
    assert "$0 (on a plan)" in Usage(turns=1, models="agy/gemini-helium").line(1)


def test_the_reviewer_is_named_by_the_agent_that_answered():
    assert reviewer_label("small-fast", ["claude-haiku-5-5-api"]) == "small-fast"
    both = ["google-ai-plan/gemini-helium", "agy/gemini-helium", "agy/gemini-helium"]
    assert reviewer_label("small-fast", both) == "OpenCode gemini-helium, agy gemini-helium via ACP"


def test_the_annotations_a_check_run_was_sent_are_counted(http_server: ScriptedServer) -> None:
    _script_comment_calls(http_server)
    http_server.route("POST", f"/repos/{REPO}/check-runs", {"id": 3})
    st = make(http_server, [0.0])
    st.gh.checks_off = False
    note = {"path": "a.py", "start_line": 1, "end_line": 1, "annotation_level": "notice", "title": "t", "message": "m"}
    st.finish("done", "", 60, 60, result={"annotations": [note] * 60})
    assert st.annotations_sent == 50
    off = make(http_server, [0.0])  # no Checks permission: nothing is written, so nothing counts as sent
    off.gh.checks_off = True
    off.finish("done", "", 1, 1, result={"annotations": [note]})
    assert off.annotations_sent == 0
