"""Follow-up review sessions: interdiff, thread reconciliation, zero-token skip, standing-firm cap, and rebase fallback."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.http_server import ScriptedServer

from strataagent import llm, repogit
from strataagent.models import PipelineRun, PrReviewThread
from strataagent.review import dispatcher, envelope, followup, post
from strataagent.review.findings import Finding, ReviewReport
from tests.unit.test_engine import FakeLlm
from tests.utils.gitfixtures import Remote, git, make_remote
from tests.utils.review_fixtures import FINDING, REPO, read_then_complete, runtime, script_pr

APP_ROUND2 = """\
def total(items):
    out = 0
    for item in items:
        out += item.price * item.qty
    return out


def first(items):
    return items[0]


def average(items):
    if not items:
        return 0
    return total(items) / len(items)


def ratio(a, b):
    return a / b
"""


def _push_commit(remote: Remote, app_text: str, message: str = "follow-up") -> str:
    git(remote.path, "checkout", "-q", "pr")
    (remote.path / "src" / "app.py").write_text(app_text)
    git(remote.path, "add", "src/app.py")
    git(remote.path, "commit", "-q", "-m", message)
    sha = git(remote.path, "rev-parse", "HEAD")
    git(remote.path, "checkout", "-q", "main")
    return sha


def _push_empty_commit(remote: Remote, message: str = "empty") -> str:
    git(remote.path, "checkout", "-q", "pr")
    git(remote.path, "commit", "-q", "--allow-empty", "-m", message)
    sha = git(remote.path, "rev-parse", "HEAD")
    git(remote.path, "checkout", "-q", "main")
    return sha


def _force_push_rebase(remote: Remote, app_text: str) -> str:
    """Create a commit on main (not descending from remote.head) to simulate a force-push/rebase."""
    git(remote.path, "checkout", "-q", "-B", "pr", remote.main_tip)
    (remote.path / "src" / "app.py").write_text(app_text)
    git(remote.path, "add", "src/app.py")
    git(remote.path, "commit", "-q", "-m", "rebased")
    sha = git(remote.path, "rev-parse", "HEAD")
    git(remote.path, "checkout", "-q", "main")
    return sha


def _graphql_threads_response(threads: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "data": {
            "repository": {
                "pullRequest": {
                    "reviewThreads": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": threads,
                    }
                }
            }
        }
    }


def _thread_node(
    thread_id: str,
    *,
    comment_id: int,
    author: str,
    body: str,
    path: str,
    line: int,
    original_commit: str,
    is_resolved: bool = False,
    replies: list[tuple[int, str, str]] = (),
    diff_hunk: str = "@@ -10,4 +10,6 @@\n+def average(items):\n+    return total(items) / len(items)",
) -> dict[str, Any]:
    comments = [
        {
            "databaseId": comment_id,
            "author": {"login": author},
            "body": body,
            "createdAt": "2026-12-09T10:00:00Z",
            "diffHunk": diff_hunk,
            "originalCommit": {"oid": original_commit},
        }
    ]
    for cid, who, text in replies:
        comments.append(
            {
                "databaseId": cid,
                "author": {"login": who},
                "body": text,
                "createdAt": "2026-12-09T11:00:00Z",
                "diffHunk": diff_hunk,
                "originalCommit": {"oid": original_commit},
            }
        )
    return {
        "id": thread_id,
        "isResolved": is_resolved,
        "path": path,
        "line": line,
        "originalLine": line,
        "comments": {"nodes": comments},
    }


def _route_graphql(
    server: ScriptedServer, threads: list[dict[str, Any]], *, resolve_thread_id: str | None = None
) -> None:
    server.route("POST", "/graphql", _graphql_threads_response(threads), once=True)
    if resolve_thread_id is not None:
        server.route(
            "POST",
            "/graphql",
            {"data": {"resolveReviewThread": {"thread": {"id": resolve_thread_id, "isResolved": True}}}},
            once=True,
        )


def test_followup_resolves_fixed_thread_and_reviews_new_work_with_interdiff_only(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote = make_remote(tmp_path)
    # Round 1: initial review of remote.head posts one finding on src/app.py:13.
    script_pr(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 1001})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    r1 = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert r1 is not None
    assert r1.status == "done"
    assert r1.findings_posted == 1

    # Round 2: author fixes average() AND adds a new bug in ratio().
    head2 = _push_commit(remote, APP_ROUND2, "fix average and add ratio")
    remote2 = Remote(path=remote.path, url=remote.url, base=remote.base, main_tip=remote.main_tip, head=head2)
    http_server.routes.clear()
    script_pr(http_server, remote2)
    _route_graphql(
        http_server,
        [
            _thread_node(
                "PRRT_1",
                comment_id=501,
                author="bot",
                body="**major · bug**: average divides by zero for an empty list\n\n_Checked: src/app.py_",
                path="src/app.py",
                line=13,
                original_commit=remote.head,
            )
        ],
        resolve_thread_id="PRRT_1",
    )
    http_server.route("POST", f"/repos/{REPO}/pulls/7/comments/501/replies", {"id": 502})
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 1002})

    new_finding = {
        "path": "src/app.py",
        "line": 19,
        "severity": "major",
        "category": "bug",
        "title": "ratio divides by zero when b is zero",
        "body": "ratio(a, b) returns a / b with no zero check on b, raising ZeroDivisionError.",
        "evidence": "interdiff src/app.py line 19",
        "confidence": "high",
    }
    fake = FakeLlm(
        [
            llm.LlmResponse(tool_calls=[llm.LlmToolCall(id="r1", name="ReadFile", arguments={"path": "src/app.py"})]),
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="c1",
                        name="Complete",
                        arguments={
                            "status": "done",
                            "summary": "average() guard added; ratio() lacks a zero check.",
                            "findings": [new_finding],
                            "thread_updates": [
                                {
                                    "thread_id": "PRRT_1",
                                    "action": "resolve_fixed",
                                    "reply": "average() now guards `if not items` before dividing.",
                                }
                            ],
                        },
                    )
                ]
            ),
        ]
    )

    r2 = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert r2 is not None
    assert r2.status == "done"
    assert r2.findings_posted == 1

    # Envelope used interdiff only (not full <diff>) and included <threads_to_reconcile>.
    prompt_sent = str(
        fake.requests[0].messages[-1]["content"]
    )  # the update; a follow-up carries on the earlier conversation
    assert "<incremental_diff " in prompt_sent
    assert "<diff " not in prompt_sent
    assert 'id="PRRT_1"' in prompt_sent

    # Reply posted, thread resolved via GraphQL, new finding posted, and DB state persisted.
    reply_reqs = [r for r in http_server.requests if r.method == "POST" and r.path.endswith("/comments/501/replies")]
    assert len(reply_reqs) == 1
    assert "if not items" in json.loads(reply_reqs[0].body)["body"]

    gql_reqs = [json.loads(r.body) for r in http_server.requests if r.method == "POST" and r.path == "/graphql"]
    resolve_reqs = [g for g in gql_reqs if "resolveReviewThread" in g.get("query", "")]
    assert [g["variables"] for g in resolve_reqs] == [{"threadId": "PRRT_1"}]

    review_reqs = [r for r in http_server.requests if r.method == "POST" and r.path.endswith("/pulls/7/reviews")]
    latest_review = json.loads(review_reqs[-1].body)
    assert len(latest_review["comments"]) == 1
    assert latest_review["comments"][0]["line"] == 19

    row = db_session.scalar(select(PrReviewThread).where(PrReviewThread.thread_id == "PRRT_1"))
    assert row is not None
    assert row.status == "resolved"


def test_followup_skips_with_zero_tokens_when_no_code_changes_and_no_replies(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote = make_remote(tmp_path)
    script_pr(http_server, remote)
    rt = runtime(http_server, remote, tmp_path, post_reviews=False)
    r1 = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])))
    assert r1 is not None
    assert r1.status == "done"

    head2 = _push_empty_commit(remote)
    remote2 = Remote(path=remote.path, url=remote.url, base=remote.base, main_tip=remote.main_tip, head=head2)
    http_server.routes.clear()
    script_pr(http_server, remote2)
    _route_graphql(http_server, [])

    fake = FakeLlm([])
    r2 = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert r2 is not None
    assert r2.status == "skipped"
    assert "no code changes or new replies" in r2.detail
    assert fake.requests == []


def test_standing_firm_reply_is_capped_at_one_across_sessions(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote = make_remote(tmp_path)
    script_pr(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 1001})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))

    # Round 2: author replies without fixing code; bot stands firm once.
    head2 = _push_empty_commit(remote, "no fix yet")
    remote2 = Remote(path=remote.path, url=remote.url, base=remote.base, main_tip=remote.main_tip, head=head2)
    http_server.routes.clear()
    script_pr(http_server, remote2)
    _route_graphql(
        http_server,
        [
            _thread_node(
                "PRRT_FIRM",
                comment_id=601,
                author="bot",
                body="**major · bug**: average divides by zero for an empty list",
                path="src/app.py",
                line=13,
                original_commit=remote.head,
                replies=[(602, "ada", "Callers never pass an empty list.")],
            )
        ],
    )
    http_server.route("POST", f"/repos/{REPO}/pulls/7/comments/601/replies", {"id": 603})

    def stand_firm_llm() -> FakeLlm:
        return FakeLlm(
            [
                llm.LlmResponse(
                    tool_calls=[
                        llm.LlmToolCall(
                            id="c1",
                            name="Complete",
                            arguments={
                                "status": "done",
                                "summary": "Stood firm on empty list.",
                                "findings": [],
                                "thread_updates": [
                                    {
                                        "thread_id": "PRRT_FIRM",
                                        "action": "reply_standing_firm",
                                        "reply": "average([]) raises ZeroDivisionError directly on public API.",
                                    }
                                ],
                            },
                        )
                    ]
                )
            ]
        )

    r2 = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=stand_firm_llm())
    assert r2 is not None
    assert r2.status == "done"
    reply_reqs = [r for r in http_server.requests if r.method == "POST" and r.path.endswith("/comments/601/replies")]
    assert len(reply_reqs) == 1

    # Round 3: author replies again; even if model tries reply_standing_firm, harness holds it back.
    head3 = _push_empty_commit(remote2, "still arguing")
    remote3 = Remote(path=remote.path, url=remote.url, base=remote.base, main_tip=remote.main_tip, head=head3)
    http_server.routes.clear()
    script_pr(http_server, remote3)
    _route_graphql(
        http_server,
        [
            _thread_node(
                "PRRT_FIRM",
                comment_id=601,
                author="bot",
                body="**major · bug**: average divides by zero for an empty list",
                path="src/app.py",
                line=13,
                original_commit=remote.head,
                replies=[
                    (602, "ada", "Callers never pass an empty list."),
                    (603, "bot", "average([]) raises ZeroDivisionError directly on public API."),
                    (604, "ada", "Still fine for us."),
                ],
            )
        ],
    )
    r3 = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=stand_firm_llm())
    assert r3 is not None
    assert r3.status == "done"
    reply_reqs_after = [
        r for r in http_server.requests if r.method == "POST" and r.path.endswith("/comments/601/replies")
    ]
    assert len(reply_reqs_after) == 1  # held back by MAX_STANDING_FIRM_REPLIES
    assert r3.pipeline_run_id is not None
    prun = db_session.get(PipelineRun, r3.pipeline_run_id)
    assert prun is not None
    out = json.loads(prun.output_json or "{}")["result"]
    assert out["thread_updates"] == [{"thread_id": "PRRT_FIRM", "action": "held_standing_firm_cap"}]


def test_force_push_rebase_falls_back_to_full_scope(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote = make_remote(tmp_path)
    script_pr(http_server, remote)
    rt = runtime(http_server, remote, tmp_path, post_reviews=False)
    dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])))

    # Force-push: new head does not descend from remote.head.
    rebased_head = _force_push_rebase(remote, APP_ROUND2)
    remote2 = Remote(
        path=remote.path, url=remote.url, base=remote.main_tip, main_tip=remote.main_tip, head=rebased_head
    )
    http_server.routes.clear()
    script_pr(http_server, remote2)
    _route_graphql(http_server, [])

    fake = FakeLlm(read_then_complete([]))
    r2 = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert r2 is not None
    assert r2.status == "done"
    prompt_sent = str(
        fake.requests[0].messages[-1]["content"]
    )  # the update; a follow-up carries on the earlier conversation
    assert 'rebased="true"' in prompt_sent
    assert "<diff " in prompt_sent
    assert "<incremental_diff " not in prompt_sent


def test_fingerprint_dedup_catches_shifted_lines_and_bot_variants_match() -> None:
    f = Finding(
        path="src/app.py",
        line=42,
        severity="major",
        category="bug",
        title="average divides by zero for an empty list",
        body="average() calls len(items) as divisor, raising ZeroDivisionError.",
        evidence="ReadFile src/app.py 40-45",
        confidence="high",
    )
    fp = followup.finding_fingerprint("src/app.py", "bug", "average divides by zero for an empty list")
    plan = post.plan_post(
        ReviewReport(summary="Checked.", findings=[f]),
        existing=[],
        head_sha="a" * 40,
        model="m",
        prior_fingerprints=[fp],
    )
    assert plan.posted == []
    assert len(plan.held) == 1
    assert "already raised" in plan.held[0][1]

    assert followup.bot_login_variants("strata-reviewer[bot]") == {"strata-reviewer[bot]", "strata-reviewer"}
    assert followup.bot_login_variants("bot") == {"bot"}
    assert followup.bot_login_variants("") == set()


def test_gate_followup_rejects_out_of_scope_and_missing_thread_updates(tmp_path: Path) -> None:
    remote = make_remote(tmp_path)
    head2 = _push_commit(remote, APP_ROUND2)
    from strata_python.gitrepo import checkout

    from strataagent.review.diff import build_diff, build_diff_between

    co = checkout(remote.url, head2, remote.main_tip, tmp_path / "co")
    full = build_diff(co, fmt="numbered")
    inc = build_diff_between(co, remote.head, head2, fmt="numbered")

    # Non-blocker on line 4 (changed in PR round 1, untouched in round 2 interdiff) is set aside, not rejected.
    old_line_finding = {
        "path": "src/app.py",
        "line": 4,
        "severity": "major",
        "category": "bug",
        "title": "old line issue",
        "body": "something on line 4 that was untouched in round 2.",
        "evidence": "ReadFile src/app.py",
    }
    args = {"findings": [{**old_line_finding}, "junk"], "thread_updates": []}
    problems = followup.gate_followup(full, inc, ["PRRT_1"], args)
    assert args["findings"] == ["junk"]  # a malformed one stays, for the gate to say what is wrong with it
    assert args["out_of_scope"] == [old_line_finding]
    assert any("missing entries for: PRRT_1" in p for p in problems)

    # Blocker on an older PR line IS allowed; resolve_fixed with empty reply is rejected.
    blocker = {**old_line_finding, "severity": "blocker"}
    problems2 = followup.gate_followup(
        full,
        inc,
        ["PRRT_1"],
        {"findings": [blocker], "thread_updates": [{"thread_id": "PRRT_1", "action": "resolve_fixed", "reply": ""}]},
    )
    assert any("requires a brief `reply`" in p for p in problems2)

    # Unknown and duplicate thread_ids, plus non-list / malformed thread_updates.
    problems3 = followup.gate_followup(
        full,
        inc,
        ["PRRT_1"],
        {
            "findings": [],
            "thread_updates": [
                {"thread_id": "PRRT_1", "action": "leave_open"},
                {"thread_id": "PRRT_1", "action": "leave_open"},
                {"thread_id": "PRRT_UNKNOWN", "action": "leave_open"},
            ],
        },
    )
    assert any("duplicate entry" in p for p in problems3)
    assert any("unknown thread_id" in p for p in problems3)

    _, bad_type = followup.parse_thread_updates("not-a-list")
    assert bad_type
    _, bad_item = followup.parse_thread_updates([{"thread_id": "PRRT_1", "action": "bogus"}])
    assert bad_item


def test_classify_envelope_and_execute_thread_updates_edge_cases(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    from strata_python.github import IssueComment

    from strataagent.review.github import ReviewThread, ThreadComment

    remote = make_remote(tmp_path)
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    threads = [
        ReviewThread("T_RESOLVED", True, "src/app.py", 10, 10, (ThreadComment(1, "bot", "old"),)),
        ReviewThread("T_HUMAN", False, "src/app.py", 10, 10, (ThreadComment(2, "ada", "human note"),)),
        ReviewThread("T_UNTOUCHED", False, "src/other.py", 5, 5, (ThreadComment(3, "bot", "plain note"),)),
    ]
    cands = followup.classify_threads(threads, None, {"bot"}, {}, rebased=False)
    assert [c.thread_id for c in cands] == ["T_UNTOUCHED"]
    assert cands[0].kind == "untouched"

    # Envelope with conventions, checks, and recent conversation.
    from strata_python.gitrepo import checkout

    from strataagent.review.diff import build_diff

    co = checkout(remote.url, remote.head, remote.main_tip, tmp_path / "co_env")
    full = build_diff(co, fmt="numbered")
    script_pr(http_server, remote)
    pr = rt.gh.pull(REPO, 7)
    env = followup.build_followup_envelope(
        pr,
        full,
        None,
        followup.PriorSession(remote.base, 1),
        cands,
        [IssueComment(id=1, author="ada", author_type="User", body="hello", created_at="2026-12-09T10:00:00Z")],
        rebased=True,
        conventions="Keep functions short.",
        checks=["pytest: run unit tests"],
    )
    assert "<conventions>" in env
    assert "<checks_available>" in env
    assert "<recent_conversation>" in env

    # With no thread to reconcile, the closing ask does not name `thread_updates` (`Complete` does not offer it then).
    bare = followup.build_followup_envelope(pr, full, None, followup.PriorSession(remote.base, 1), [], [], rebased=True)
    assert "<threads_to_reconcile>\n" not in bare
    assert bare.rstrip().endswith("Report any new defects in `findings`, then finish with Complete.")

    # execute_thread_updates: leave_open, dry_run resolve_conceded + reply_standing_firm, unknown id, and GitHub error.
    cands_map = {
        "T1": {
            "thread_id": "T1",
            "root_comment_id": 701,
            "path": "src/app.py",
            "line": 10,
            "at_sha": remote.head,
            "root_body": "old finding",
            "standing_firm_count": 0,
            "fingerprint": "fp1",
        },
        "T2": {
            "thread_id": "T2",
            "root_comment_id": 702,
            "path": "src/app.py",
            "line": 12,
            "at_sha": remote.head,
            "root_body": "other finding",
            "standing_firm_count": 0,
            "fingerprint": "fp2",
        },
    }
    dry = followup.execute_thread_updates(
        db_session,
        rt.gh,
        REPO,
        7,
        [
            followup.ThreadUpdate(thread_id="UNKNOWN", action="leave_open"),
            followup.ThreadUpdate(thread_id="T1", action="leave_open"),
            followup.ThreadUpdate(thread_id="T1", action="resolve_conceded", reply="Fair point, withdrawing."),
            followup.ThreadUpdate(thread_id="T2", action="reply_standing_firm", reply="Still fails on None."),
        ],
        cands_map,
        post_reviews=False,
    )
    assert dry.left_open == 1
    assert dry.resolved == 1
    assert dry.replied == 1

    # Live resolve_conceded updates existing row to withdrawn; reply/resolve errors are logged without crashing.
    http_server.route("POST", f"/repos/{REPO}/pulls/7/comments/701/replies", {"id": 711})
    http_server.route("POST", "/graphql", {"errors": [{"message": "forbidden"}]}, once=True)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/comments/702/replies", {"message": "boom"}, status=500)
    live = followup.execute_thread_updates(
        db_session,
        rt.gh,
        REPO,
        7,
        [
            followup.ThreadUpdate(thread_id="T1", action="resolve_conceded", reply="Acknowledged @outsider, closing."),
            followup.ThreadUpdate(thread_id="T2", action="resolve_fixed", reply="Fixed, @other."),
        ],
        cands_map,
        post_reviews=True,
    )
    assert live.resolved == 1
    assert any("error" in d for d in live.details)
    # Only what reached GitHub counts as delivered: the reply that was refused was rewritten but never sent.
    assert [r.kind for r in live.rewrites] == ["mention", "mention"]
    assert [r.kind for r in live.delivered] == ["mention"]
    assert dry.delivered == []
    row = db_session.scalar(select(PrReviewThread).where(PrReviewThread.thread_id == "T1"))
    assert row is not None
    assert row.status == "withdrawn"


def test_neither_review_prompt_carries_the_changed_contract_line():
    # The line lowered ReviewBench recall by 6.2 points (paired t -2.4, 57 PRs) and was reverted (docs/review-prompt-changes.md, v6).
    # The follow-up prompt is the first prompt plus its own rules, so it loses the line too (its effect there is not measured).
    for prompt in (envelope.SYSTEM_PROMPT, followup.FOLLOWUP_SYSTEM_PROMPT):
        assert "break an unchanged consumer" not in prompt
        assert "no evidence for a finding" not in prompt


def _status_bodies(http_server: ScriptedServer) -> list[str]:
    return [
        json.loads(r.body)["body"]
        for r in http_server.requests
        if (r.method in ("POST", "PATCH") and "/issues/" in r.path and r.path.endswith("/comments"))
        or (r.method == "PATCH" and "/issues/comments/" in r.path)
    ]


def test_followup_status_comment_shows_incremental_plan_zero_token_skip_and_large_pr_interdiff(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote = make_remote(tmp_path)
    script_pr(http_server, remote, 7)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 9})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)

    # Round 1: initial review completes.
    r1 = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert r1 is not None
    assert r1.status == "done"

    # Round 2: empty commit -> zero-token skip explains why in the follow-up status comment.
    from dataclasses import replace

    empty_sha = _push_empty_commit(remote)
    remote2 = replace(remote, head=empty_sha)
    http_server.routes.clear()
    script_pr(http_server, remote2, 7)
    http_server.route("POST", "/graphql", _graphql_threads_response([]))
    r2 = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm())
    assert r2 is not None
    assert r2.status == "skipped"
    assert (
        f"No follow-up review of `{empty_sha[:8]}` (since `{remote.head[:8]}`, automated): no code changes or new replies"
        in _status_bodies(http_server)[-1]
    )

    # Round 3: small incremental commit on a PR whose total file count exceeds MAX_REVIEW_FILES.
    # It must NOT be prematurely skipped by whole-PR size_reason; instead it runs an incremental follow-up
    # and publishes the incremental plan + outcome in the status comment.
    head3 = _push_commit(remote, APP_ROUND2)
    remote3 = replace(remote, head=head3)
    from tests.utils.review_fixtures import pr_json

    http_server.routes.clear()
    # ScriptedServer answers with the first route registered for a request, so this oversized pull is what round 3 reads, not script_pr's small one
    http_server.route(
        "GET", f"/repos/{REPO}/pulls/7", pr_json(remote3, 7, additions=2000, deletions=500, changed_files=50)
    )
    script_pr(http_server, remote3, 7)
    http_server.route("POST", "/graphql", _graphql_threads_response([]))
    before = len(_status_bodies(http_server))
    r3 = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([])))
    assert r3 is not None
    assert r3.status == "done"
    r3_bodies = _status_bodies(http_server)[before:]
    assert any(f"incremental diff `{remote.head[:8]}..{head3[:8]}`" in b for b in r3_bodies)
    assert f"Follow-up review of `{head3[:8]}` (incremental from `{remote.head[:8]}`" in r3_bodies[-1]

    # Round 4: follow-up head skipped early (e.g. converted to draft) says why it is not running a follow-up.
    head4 = _push_empty_commit(remote, message="wip")
    remote4 = replace(remote, head=head4)
    http_server.routes.clear()
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote4, 7, draft=True))
    script_pr(http_server, remote4, 7)
    r4 = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm())
    assert r4 is not None
    assert r4.status == "skipped"
    assert (
        f"Not running follow-up review of `{head4[:8]}` (since `{head3[:8]}`, automated): it is a draft"
        in _status_bodies(http_server)[-1]
    )


def test_both_review_prompts_say_plain_text_stays_visible_on_later_turns() -> None:
    """v7 (docs/review-prompt-changes.md): notes belong in plain text; without the line the model wrote them as comments in tool calls."""
    for prompt in (envelope.SYSTEM_PROMPT, followup.FOLLOWUP_SYSTEM_PROMPT):
        assert "Anything you write as plain text stays in the conversation" in prompt


@pytest.mark.parametrize(
    ("name", "args", "text", "read"),
    [
        ("ReadFile", {"path": "src/a.py"}, "x = 1", True),
        ("ReadFile", {"path": "src/a.py", "at": "base"}, "x = 1", False),
        ("FileDiff", {}, "M src/a.py", False),  # the listing of changed files
        ("FileDiff", {"path": "src/a.py"}, "@@", True),
        ("Grep", {"pattern": "x"}, "src/a.py:1:x = 1", True),
        ("Grep", {"pattern": "x"}, "src/b.py:1:import src/a.py", False),  # only a mention in another file
        ("DiffPage", {"page": 2}, "diff --git a/src/a.py b/src/a.py\n@@", True),
        ("DiffPage", {"page": 2}, "diff --git a/src/b.py b/src/b.py\n+# see src/a.py", False),
        ("ListFiles", {"path": "src"}, "src/a.py", False),
    ],
)
def test_only_a_look_at_the_new_head_counts_as_reading(name: str, args: dict[str, str], text: str, read: bool) -> None:
    assert followup._read_of(name, args, text, "src/a.py") is read


def test_every_fault_in_the_answers_is_reported_at_once_and_usual_spellings_are_taken(tmp_path: Path) -> None:
    remote = make_remote(tmp_path)
    from strata_python.gitrepo import checkout

    from strataagent.review.diff import build_diff

    full = build_diff(checkout(remote.url, remote.head, remote.main_tip, tmp_path / "co"), fmt="numbered")
    carried = {1: {"path": "src/app.py", "line": 4}}
    args: dict[str, Any] = {
        "findings": [],
        "thread_updates": [{"id": "PRRT_1", "status": "fixed", "note": "it checks now"}, {"thread_id": "PRRT_9"}],
        "carried_updates": [{"ref": "1", "status": "gone"}],
    }
    problems = followup.gate_followup(full, None, ["PRRT_1"], args, carried, threads={"PRRT_1": "src/app.py"})
    text = "\n".join(problems)
    assert "PRRT_1" not in "".join(p for p in problems if "missing entries" in p)
    assert "thread_update 2: action: Field required" in text
    assert "verdict must be one of" in text
    assert "`note` says what you read" in text
    unknown = followup.gate_followup(
        full,
        None,
        ["PRRT_1"],
        {"findings": [], "thread_updates": [{"thread_id": "PRRT_9", "action": "leave_open"}]},
        threads={"PRRT_1": "src/app.py"},
    )
    assert any("Valid ids: PRRT_1 (src/app.py)" in p for p in unknown)
    bare = followup.gate_followup(full, None, [], {"findings": [], "carried_updates": [{"ref": "1"}]}, carried)
    assert any("verdict must be one of" in p for p in bare)


def test_a_file_renamed_since_is_named_as_it_is_now(tmp_path: Path) -> None:
    from strata_python.gitrepo import checkout

    remote = make_remote(tmp_path)
    head2 = _push_commit(remote, APP_ROUND2)
    co = checkout(remote.url, head2, remote.main_tip, tmp_path / "co")
    assert repogit.renamed_to(co, remote.head, "src/app.py") == "src/app.py"
    git(remote.path, "checkout", "-q", "pr")
    git(remote.path, "mv", "src/app.py", "src/main.py")
    git(remote.path, "commit", "-q", "-m", "move")
    moved = git(remote.path, "rev-parse", "HEAD")
    git(remote.path, "checkout", "-q", "main")
    after = checkout(remote.url, moved, remote.main_tip, tmp_path / "after")
    assert repogit.renamed_to(after, head2, "src/app.py") == "src/main.py"
    assert repogit.renamed_to(co, "", "gone.py") == "gone.py"
