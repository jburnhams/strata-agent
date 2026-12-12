import datetime
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from strata_python.http_server import ScriptedServer

from strataagent.models import PrReview, PrReviewQueue
from strataagent.review import dispatcher, queue
from tests.unit.test_engine import FakeLlm
from tests.utils.gitfixtures import Remote, make_remote
from tests.utils.review_fixtures import FINDING, REPO, pr_json, read_then_complete, runtime, script_pr, script_status


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    return make_remote(tmp_path)


def test_a_pr_is_queued_once_and_taken_oldest_first(db_session: Session) -> None:
    assert queue.enqueue(db_session, REPO, 7, "a head to review") == "queued"
    assert queue.enqueue(db_session, REPO, 7, "again") == "waiting"  # one row per PR, not per push
    assert queue.enqueue(db_session, REPO, 8) == "queued"
    assert queue.waiting(db_session) == 2
    assert queue.ahead_of(db_session, REPO, 8) == 1
    first = queue.claim(db_session, "w1")
    assert first is not None
    assert (first.number, first.status, first.claimed_by, first.attempts) == (
        7,
        "claimed",
        "w1",
        1,
    )
    second = queue.claim(db_session, "w2")
    assert second is not None
    assert second.number == 8
    assert queue.claim(db_session, "w3") is None  # both are taken: nothing for a third slot


def test_a_push_while_the_pr_is_being_reviewed_puts_it_back_at_the_end_when_done(db_session: Session) -> None:
    queue.enqueue(db_session, REPO, 7)
    item = queue.claim(db_session, "w1")
    assert item is not None
    assert queue.enqueue(db_session, REPO, 7, "a push") == "again"
    assert queue.enqueue(db_session, REPO, 7, "another push") == "again"
    assert queue.finish(db_session, item.id) is True  # asked for again: queued, not removed
    row = db_session.scalars(select(PrReviewQueue)).one()
    assert (row.status, row.claimed_by, row.again, row.attempts) == ("queued", "", False, 0)
    again = queue.claim(db_session, "w2")
    assert again is not None
    assert queue.finish(db_session, again.id) is False
    assert db_session.scalars(select(PrReviewQueue)).all() == []


def test_a_claim_whose_lease_has_lapsed_is_taken_again_but_a_live_one_is_not(db_session: Session) -> None:
    queue.enqueue(db_session, REPO, 7)
    item = queue.claim(db_session, "dead")
    assert item is not None
    assert queue.claim(db_session, "w2") is None
    item.claimed_at = datetime.datetime.now(datetime.UTC) - queue.LEASE - datetime.timedelta(minutes=1)
    db_session.commit()
    assert queue.waiting(db_session) == 1
    taken = queue.claim(db_session, "w2")
    assert taken is not None
    assert taken.claimed_by == "w2"
    assert taken.attempts == 2


def test_a_failure_outside_the_review_returns_the_pr_until_the_attempts_run_out(db_session: Session) -> None:
    queue.enqueue(db_session, REPO, 7)
    for n in range(queue.MAX_ATTEMPTS):
        item = queue.claim(db_session, "w")
        assert item is not None
        assert item.attempts == n + 1
        queue.release(db_session, item.id)
    assert (
        db_session.scalars(select(PrReviewQueue)).all() == []
    )  # dropped; the next poll adds it again if it still needs a review


def test_enqueue_pass_adds_every_pr_with_a_head_to_review_once_and_reviews_nothing(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    http_server.route("GET", f"/repos/{REPO}/pulls", [pr_json(remote, 7), pr_json(remote, 8)])
    rt = runtime(http_server, remote, tmp_path)
    added = dispatcher.enqueue_pass(db_session, rt, [REPO])
    assert added == [(REPO, 7, "queued"), (REPO, 8, "queued")]
    assert dispatcher.enqueue_pass(db_session, rt, [REPO]) == []  # already waiting
    assert db_session.scalars(select(PrReview)).all() == []  # nothing was reviewed or even looked up beyond the listing


def test_enqueue_pass_says_so_on_the_pr(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    http_server.route("GET", f"/repos/{REPO}/pulls", [pr_json(remote, 7)])
    script_status(http_server, 7)
    http_server.route("GET", f"/repos/{REPO}/issues/7/comments", [])
    http_server.route("POST", f"/repos/{REPO}/issues/7/comments", {"id": 1})
    http_server.route("GET", f"/repos/{REPO}/pulls/7/comments", [])
    http_server.route("GET", f"/repos/{REPO}/pulls/7/reviews", [])
    rt = runtime(http_server, remote, tmp_path, post_reviews=True)
    dispatcher.enqueue_pass(db_session, rt, [REPO])
    bodies = [
        r.body.decode() for r in http_server.requests if r.method == "POST" and r.path.endswith("/issues/7/comments")
    ]
    assert len(bodies) == 1
    assert "Queued for review" in bodies[0]
    assert "it is next" in bodies[0]


def test_a_worker_reviews_the_head_the_pr_has_when_it_takes_it(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    queue.enqueue(db_session, REPO, 7, "a head to review")
    script_pr(http_server, remote, 7)  # the PR as the worker finds it, whatever it was when queued
    rt = runtime(http_server, remote, tmp_path)
    rows = dispatcher.work(db_session, rt, llm_client=FakeLlm(read_then_complete([FINDING])), worker="w1")
    assert [(r.number, r.status, r.head_sha) for r in rows] == [(7, "done", remote.head)]
    assert queue.waiting(db_session) == 0
    assert db_session.scalars(select(PrReviewQueue)).all() == []
    # queued again with the head already reviewed: validated at pick-up, nothing is reviewed twice
    queue.enqueue(db_session, REPO, 7)
    assert dispatcher.work(db_session, rt, llm_client=FakeLlm(), worker="w1") == []
    assert db_session.scalars(select(PrReviewQueue)).all() == []


def test_a_worker_drops_a_pr_that_was_closed_while_it_waited_and_returns_one_that_errors(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    queue.enqueue(db_session, REPO, 7)
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, state="closed"))
    rt = runtime(http_server, remote, tmp_path)
    assert dispatcher.work(db_session, rt, llm_client=FakeLlm(), worker="w1") == []
    assert db_session.scalars(select(PrReview)).all() == []
    assert queue.waiting(db_session) == 0
    queue.enqueue(db_session, REPO, 8)
    http_server.route("GET", f"/repos/{REPO}/pulls/8", {"message": "boom"}, status=500)  # GitHub answers an error
    dispatcher.work(db_session, rt, llm_client=FakeLlm(), worker="w1", max_items=1)
    row = db_session.scalars(select(PrReviewQueue)).one()
    assert (row.number, row.status) == (8, "queued")  # back for another take


def test_a_slot_that_keeps_renewing_keeps_its_claim_and_one_that_stops_loses_it(db_session: Session) -> None:
    queue.enqueue(db_session, REPO, 7)
    item = queue.claim(db_session, "w1")
    assert item is not None
    item.claimed_at = datetime.datetime.now(datetime.UTC) - queue.LEASE + datetime.timedelta(seconds=5)
    db_session.commit()
    assert queue.renew(db_session, item.id, "w1") is True  # alive: the lease starts again
    assert queue.waiting(db_session) == 0
    assert queue.renew(db_session, item.id, "someone-else") is False  # not its claim
    item.claimed_at = datetime.datetime.now(datetime.UTC) - queue.LEASE - datetime.timedelta(minutes=1)
    db_session.commit()
    assert queue.waiting(db_session) == 1  # it stopped: after a restart the PR is waiting again


def test_after_a_restart_the_review_the_dead_slot_left_running_is_taken_up_again(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    now = datetime.datetime.now(datetime.UTC)
    db_session.add(PrReview(repo=REPO, number=7, head_sha=remote.head, status="running", created=now, updated=now))
    queue.enqueue(db_session, REPO, 7)
    dead = queue.claim(db_session, "dead")  # the slot that was reviewing it when the service stopped
    assert dead is not None
    dead.claimed_at = now - queue.LEASE - datetime.timedelta(minutes=1)
    db_session.commit()
    script_pr(http_server, remote, 7)
    rt = runtime(http_server, remote, tmp_path)
    rows = dispatcher.work(db_session, rt, llm_client=FakeLlm(read_then_complete([FINDING])), worker="w2")
    assert [(r.number, r.status) for r in rows] == [
        (7, "done")
    ]  # not left `running` for the two hours before polls call it interrupted
    assert db_session.scalars(select(PrReviewQueue)).all() == []


def test_the_heartbeat_renews_the_claim_while_the_body_runs(tmp_path: Path) -> None:
    import time

    from sqlalchemy import create_engine

    from strataagent.models import Base

    engine = create_engine(
        f"sqlite:///{tmp_path / 'queue.db'}"
    )  # a file database: the heartbeat's thread has a session of its own
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        queue.enqueue(s, REPO, 7)
        item = queue.claim(s, "w1")
        assert item is not None
        old = datetime.datetime.now(datetime.UTC) - datetime.timedelta(minutes=5)
        item.claimed_at = old
        s.commit()
        with queue.heartbeat(lambda: Session(engine), item.id, "w1", every=0.05):
            time.sleep(0.4)
        s.refresh(item)
        at = item.claimed_at
        assert at is not None
        assert (at if at.tzinfo else at.replace(tzinfo=datetime.UTC)) > old + datetime.timedelta(minutes=4)


def test_a_push_meant_for_a_dead_slot_or_a_released_take_is_not_lost(db_session: Session) -> None:
    queue.enqueue(db_session, REPO, 7)
    dead = queue.claim(db_session, "dead")
    assert dead is not None
    assert queue.enqueue(db_session, REPO, 7, "a push") == "again"
    dead.claimed_at = datetime.datetime.now(datetime.UTC) - queue.LEASE - datetime.timedelta(minutes=1)
    db_session.commit()
    retake = queue.claim(db_session, "w2")
    assert retake is not None
    assert retake.again is True
    assert queue.finish(db_session, retake.id) is True  # so the PR goes back instead of being deleted
    again = queue.claim(db_session, "w3")
    assert again is not None
    queue.enqueue(db_session, REPO, 7, "another push")
    queue.release(db_session, again.id)  # the take failed outside the review
    row = db_session.scalars(select(PrReviewQueue)).one()
    assert (row.status, row.again) == ("queued", True)


def test_a_pr_still_being_pushed_to_goes_back_and_the_slot_ends(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path, db_session: Session
) -> None:
    queue.enqueue(db_session, REPO, 7)
    now = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    http_server.route("GET", f"/repos/{REPO}/pulls/7", pr_json(remote, 7, updated_at=now))
    rt = runtime(http_server, remote, tmp_path)
    rows = dispatcher.work(db_session, rt, llm_client=FakeLlm(), worker="w1", settle=120)
    assert rows == []
    assert db_session.scalars(select(PrReview)).all() == []
    row = db_session.scalars(select(PrReviewQueue)).one()
    assert (row.status, row.attempts) == ("queued", 0)  # waiting for the next slot, the take not counted
