"""A review that is asked for again carries on the earlier one instead of starting over: its unposted findings are checked against the
new head, its conversation is resumed, and a forced second look on the same head reads the earlier review too."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session
from strata_python.http_server import ScriptedServer

from strataagent import llm
from strataagent.models import AgentRun, PrReview
from strataagent.review import dispatcher, followup, pipeline
from tests.unit.test_engine import FakeLlm
from tests.unit.test_review_followup import (
    APP_ROUND2,
    _push_commit,  # pyright: ignore[reportPrivateUsage]
    _push_empty_commit,  # pyright: ignore[reportPrivateUsage]
    _route_graphql,  # pyright: ignore[reportPrivateUsage]
)
from tests.unit.test_review_pipeline import posts
from tests.utils.gitfixtures import Remote, make_remote
from tests.utils.review_fixtures import FINDING, REPO, pr_json, read_then_complete, runtime, script_pr, script_status

# A finding on a line the second round added (the diff shows it), as the first round might have reported it on code that then moved.
MOVED = {**FINDING, "line": 19, "title": "ratio divides by zero when b is zero"}


def _complete(**args: Any) -> llm.LlmResponse:
    return llm.LlmResponse(
        tool_calls=[
            llm.LlmToolCall(id="c1", name="Complete", arguments={"status": "done", "summary": "Checked.", **args})
        ]
    )


def _read_app() -> llm.LlmResponse:
    """A read of the new head, which a resumed follow-up must make before it calls a finding fixed or still there."""
    return llm.LlmResponse(tool_calls=[llm.LlmToolCall(id="r1", name="ReadFile", arguments={"path": "src/app.py"})])


def _stale_review(server: ScriptedServer, remote: Remote, remote2: Remote, tmp_path: Path, db: Session) -> Any:
    """A review of `remote.head` that finds FINDING and ends stale: the PR was pushed to (`remote2.head`) while it ran."""
    for _ in range(2):  # the dispatcher and the context stage see the head
        server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote), once=True)
    server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote2))  # the post stage sees the push
    server.route("GET", f"/repos/{REPO}/pulls/7/files", [{"filename": "src/app.py", "status": "modified"}])
    server.route("GET", f"/repos/{REPO}/pulls/7/comments", [])
    server.route("GET", f"/repos/{REPO}/issues/7/comments", [])
    server.route("GET", f"/repos/{REPO}/pulls/7/reviews", [])
    script_status(server)
    rt = runtime(server, remote, tmp_path, post_reviews=True)
    row = dispatcher.review_pr(db, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert row is not None
    assert (row.status, row.findings_total, row.findings_posted) == ("stale", 1, 0)
    assert posts(server) == []
    return rt


def test_a_review_cut_short_by_a_push_is_continued_and_told_it_was_not_finished(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote, remote2 = _two_heads(tmp_path)
    for _ in range(2):
        http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote), once=True)
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote2))
    http_server.route("GET", f"/repos/{REPO}/pulls/7/files", [{"filename": "src/app.py", "status": "modified"}])
    http_server.route("GET", f"/repos/{REPO}/pulls/7/comments", [])
    http_server.route("GET", f"/repos/{REPO}/issues/7/comments", [])
    http_server.route("GET", f"/repos/{REPO}/pulls/7/reviews", [])
    script_status(http_server)
    rt = runtime(http_server, remote, tmp_path, post_reviews=True, watch_head_s=1e-9)
    stale = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert stale is not None
    assert stale.status == "stale"

    _next_round(http_server, remote2)
    fake = FakeLlm(
        [
            _read_app(),
            _complete(
                findings=[],
                carried_updates=[{"ref": 1, "verdict": "fixed", "note": "average() now guards the zero case"}],
            ),
        ]
    )
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert row is not None
    assert (row.status, row.findings_posted) == ("done", 0)
    assert followup.CUT_NOTE in str(fake.requests[0].messages[-1]["content"])


def test_a_carried_finding_survives_a_follow_up_that_is_split_between_reviewers(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote, remote2 = _two_heads(tmp_path)
    rt = _stale_review(http_server, remote, remote2, tmp_path, db_session)
    _next_round(http_server, remote2)
    monkeypatch.setattr(pipeline, "MAX_REVIEW_LINES", 2)  # the scope is now over the limits: it is split
    fake = FakeLlm(
        [
            _complete(
                findings=[], carried_updates=[{"ref": 1, "verdict": "still_valid", "line": 19, "note": "read ratio()"}]
            )
        ]
    )
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert row is not None
    assert (row.status, row.findings_total, row.findings_posted) == ("done", 1, 1)
    assert "reviewer 1 of 1" in fake.requests[0].system
    assert '<finding ref="1" at="src/app.py:13"' in str(fake.requests[0].messages[-1]["content"])
    posted = posts(http_server)[0].json()["comments"]
    assert [(c["path"], c["line"]) for c in posted] == [("src/app.py", 19)]


def _next_round(server: ScriptedServer, remote2: Remote) -> None:
    server.routes.clear()
    script_pr(server, remote2)
    _route_graphql(server, [])
    server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 2001})


def _two_heads(tmp_path: Path) -> tuple[Remote, Remote]:
    remote = make_remote(tmp_path)
    head2 = _push_commit(remote, APP_ROUND2, "fix average and add ratio")
    return remote, Remote(path=remote.path, url=remote.url, base=remote.base, main_tip=remote.main_tip, head=head2)


def test_an_unposted_review_is_checked_against_the_new_head_and_its_conversation_is_resumed(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote, remote2 = _two_heads(tmp_path)
    rt = _stale_review(http_server, remote, remote2, tmp_path, db_session)
    stale = db_session.query(PrReview).one()
    _next_round(http_server, remote2)

    # The earlier review put its finding on line 13; the reviewer finds it moved to line 19 and still holds.
    fake = FakeLlm(
        [
            _read_app(),
            _complete(
                findings=[], carried_updates=[{"ref": 1, "verdict": "still_valid", "line": 19, "note": "read ratio()"}]
            ),
        ]
    )
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert row is not None
    assert (row.status, row.findings_total, row.findings_posted) == ("done", 1, 1)

    request = fake.requests[0]
    assert len(request.messages) > 2  # the earlier conversation, then the update
    assert "<pull_request>" in str(request.messages[0]["content"])  # its own opening message, kept
    update = str(request.messages[-1]["content"])
    assert '<finding ref="1" at="src/app.py:13"' in update
    assert "average divides by zero" in update
    assert "<incremental_diff " in update
    assert "carried_updates" in json.dumps(request.tools)
    posted = posts(http_server)[0].json()["comments"]
    assert [(c["path"], c["line"]) for c in posted] == [("src/app.py", 19)]
    assert "average divides by zero" in posted[0]["body"]

    prun = db_session.get(AgentRun, db_session.query(AgentRun).order_by(AgentRun.id.desc()).first().id)  # type: ignore[union-attr]
    assert prun is not None
    assert json.loads(prun.state_json)["resumed_from"] != prun.id
    assert stale.id != row.id


def test_a_carried_finding_that_the_new_commits_fixed_is_dropped(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote, remote2 = _two_heads(tmp_path)
    rt = _stale_review(http_server, remote, remote2, tmp_path, db_session)
    _next_round(http_server, remote2)
    fake = FakeLlm(
        [
            _read_app(),
            _complete(findings=[], carried_updates=[{"ref": 1, "verdict": "fixed", "note": "average() now guards"}]),
        ]
    )
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert row is not None
    assert (row.detail, row.findings_total) == ("clean", 0)
    assert posts(http_server) == []


def test_the_gate_sends_back_a_review_that_leaves_a_carried_finding_unanswered(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote, remote2 = _two_heads(tmp_path)
    rt = _stale_review(http_server, remote, remote2, tmp_path, db_session)
    _next_round(http_server, remote2)
    answered = _complete(findings=[], carried_updates=[{"ref": 1, "verdict": "fixed", "note": "guarded now"}])
    fake = FakeLlm([_read_app(), _complete(findings=[]), answered])
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert row is not None
    assert row.status == "done"
    refusal = [m for m in fake.requests[2].messages if m["role"] == "tool"][-1]["content"]
    assert "carried_updates missing entries for refs: 1" in refusal


def test_when_no_code_changed_the_unposted_findings_are_posted_without_asking_the_model(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote = make_remote(tmp_path)
    head2 = _push_empty_commit(remote, "retrigger CI")
    remote2 = Remote(path=remote.path, url=remote.url, base=remote.base, main_tip=remote.main_tip, head=head2)
    rt = _stale_review(http_server, remote, remote2, tmp_path, db_session)
    _next_round(http_server, remote2)
    fake = FakeLlm([])
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert row is not None
    assert (row.status, row.findings_total, row.findings_posted) == ("done", 1, 1)
    assert fake.requests == []
    assert [(c["path"], c["line"]) for c in posts(http_server)[0].json()["comments"]] == [("src/app.py", 13)]


def test_a_review_asked_for_again_on_the_same_head_carries_on_the_earlier_one(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote = make_remote(tmp_path)
    script_pr(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 1001})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    first = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    assert first is not None
    assert first.findings_posted == 1
    _route_graphql(http_server, [])

    fake = FakeLlm([_complete(findings=[])])
    again = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake, force=True)
    assert again is not None
    assert again.id != first.id
    assert len(fake.requests[0].messages) > 2
    update = str(fake.requests[0].messages[-1]["content"])
    assert "asked for again on the same head" in update
    assert "<incremental_diff base" not in update
    assert "<diff " not in update  # it already read the diff


def test_fresh_asks_for_a_review_from_nothing(http_server: ScriptedServer, tmp_path: Path, db_session: Session) -> None:
    remote = make_remote(tmp_path)
    script_pr(http_server, remote)
    http_server.route("POST", f"/repos/{REPO}/pulls/7/reviews", {"id": 1001})
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=FakeLlm(read_then_complete([FINDING])))
    fake = FakeLlm(read_then_complete([]))
    again = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake, force=True, fresh=True)
    assert again is not None
    assert len(fake.requests[0].messages) == 1
    assert "<diff " in str(fake.requests[0].messages[0]["content"])


CARRIED = [
    {**FINDING, "line": 5},
    {**FINDING, "line": 9, "title": "second problem"},
]


class _File:
    elided = None
    anchors = frozenset({5, 9, 12})


class _Diff:
    def file(self, path: str) -> _File | None:
        return _File() if path == "src/app.py" else None


def test_every_carried_finding_must_be_answered_and_a_kept_one_must_be_on_a_line_the_diff_shows() -> None:
    diff: Any = _Diff()
    ok = [
        {"ref": 1, "verdict": "still_valid", "note": "same code"},
        {"ref": 2, "verdict": "wrong", "note": "dead branch"},
    ]
    assert followup.carried_problems(diff, followup.numbered(CARRIED), ok) == []
    assert followup.carried_problems(diff, followup.numbered(CARRIED), ok[:1]) == [
        "carried_updates missing entries for refs: 2."
    ]
    # A line the diff does not show is placed, as a new finding's is: the nearest one when close, else the file.
    near = [{"ref": 1, "verdict": "still_valid", "line": 14, "note": "moved"}, ok[1]]
    assert followup.carried_problems(diff, followup.numbered(CARRIED), near) == []
    assert near[0]["line"] == 12
    far = [{"ref": 1, "verdict": "still_valid", "line": 99, "note": "moved"}, ok[1]]
    assert followup.carried_problems(diff, followup.numbered(CARRIED), far) == []
    [kept] = followup.kept_carried(followup.numbered(CARRIED), far)
    assert (kept["file_level"], kept["line"]) == (True, 99)
    # A line left as it was is from before the change, so it is asked for.
    stale = followup.carried_problems(diff, followup.numbered([{**CARRIED[0], "line": 40}]), ok[:1])
    assert "which the diff does not show" in stale[0]
    assert followup.carried_problems(
        diff, followup.numbered(CARRIED), [*ok, {"ref": 3, "verdict": "fixed", "note": "n/a x"}]
    )[0].startswith("carried_update 3: ref 3 is not one of [1, 2]")
    assert "duplicate" in followup.carried_problems(diff, followup.numbered(CARRIED), [*ok, ok[0]])[0]
    assert followup.carried_problems(diff, {}, None) == []


def test_the_kept_findings_are_the_still_valid_ones_on_their_current_lines() -> None:
    updates = [
        {"ref": 2, "verdict": "still_valid", "line": 12, "note": "moved down"},
        {"ref": 1, "verdict": "wrong", "note": "not a defect"},
    ]
    kept = followup.kept_carried(followup.numbered(CARRIED), updates)
    assert [(k["title"], k["line"]) for k in kept] == [("second problem", 12)]
    assert followup.kept_carried(followup.numbered(CARRIED), None) == []


def test_a_carried_finding_can_move_file_and_range() -> None:
    f = {"path": "a.py", "line": 5, "end_line": 9}
    assert followup.apply_carried(f, {"path": "b.py"}) == {"path": "b.py", "line": 5, "end_line": 9}
    assert followup.apply_carried(f, {"end_line": 12})["end_line"] == 12  # a range stated on its own is applied
    assert followup.apply_carried(f, {"line": 7})["end_line"] is None  # a moved start drops the old end


def test_a_resumed_follow_up_counts_the_lines_its_diff_shows_as_read(
    http_server: ScriptedServer, tmp_path: Path, db_session: Session
) -> None:
    remote, remote2 = _two_heads(tmp_path)
    rt = _stale_review(http_server, remote, remote2, tmp_path, db_session)
    _next_round(http_server, remote2)
    answer = _complete(findings=[], carried_updates=[{"ref": 1, "verdict": "fixed", "note": "guarded now"}])
    fake = FakeLlm([answer])
    row = dispatcher.review_pr(db_session, rt, REPO, 7, llm_client=fake)
    assert row is not None
    assert row.status == "done"
    assert len(fake.requests) == 1  # accepted at once: line 13 is in the diff the run was sent
    assert "<incremental_diff" in str(fake.requests[0].messages[-1]["content"])
