"""The review queue: the poll adds pull requests, workers take them (docs/review.md, "The review queue").

A row is a pull request, not a head: whoever takes it reviews the head the PR has then (`dispatcher.review_pr` fetches it and checks
again whether it is wanted), so a push while a PR waits changes nothing, and a push while it is being reviewed (`again`) puts it back
at the end when that review is over. A claim is a lease: a worker that dies leaves its row claimed, and once the lease has lapsed any
worker takes it again."""

import datetime
from typing import Any

from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.orm import Session

from strataagent.models import PrReviewQueue

# A review of one PR may run for an hour or more (the unit allows four hours): only a claim older than this is taken to be dead.
LEASE = datetime.timedelta(hours=5)
# A PR whose review keeps failing outside the review itself is dropped after this many takes; the next poll adds it again if it still needs one.
MAX_ATTEMPTS = 3


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def enqueue(s: Session, repo: str, number: int, reason: str = "") -> str:
    """Put a PR in the queue. "queued" when it was added, "waiting" when it was already there, "again" when a worker has it now and will
    put it back when it is done."""
    row = s.scalar(select(PrReviewQueue).where(PrReviewQueue.repo == repo, PrReviewQueue.number == number))
    if row is None:
        s.add(PrReviewQueue(repo=repo, number=number, enqueued=_now(), reason=reason[:200]))
        try:
            s.commit()
            return "queued"
        except Exception:  # another poll added it between the read and the insert
            s.rollback()
            return "waiting"
    if row.status == "claimed" and not _lapsed(row):
        if row.again:
            return "again"
        row.again = True
        row.reason = reason[:200] or row.reason
        s.commit()
        return "again"
    return "waiting"


def _lapsed(row: PrReviewQueue) -> bool:
    at = row.claimed_at
    if at is None:
        return True
    return _now() - (at if at.tzinfo else at.replace(tzinfo=datetime.UTC)) > LEASE


def _next() -> Select[Any]:
    cutoff = _now() - LEASE
    return (
        select(PrReviewQueue.id)
        .where(
            (PrReviewQueue.status == "queued")
            | ((PrReviewQueue.status == "claimed") & (PrReviewQueue.claimed_at < cutoff))
        )
        .order_by(PrReviewQueue.enqueued, PrReviewQueue.id)
        .limit(1)
        .with_for_update(
            skip_locked=True
        )  # another worker's pick is passed over, not waited for (ignored where there is one writer)
    )


def claim(s: Session, worker: str) -> PrReviewQueue | None:
    """Take the oldest waiting PR for `worker`, or one whose claim has lapsed; None when the queue is empty. Atomic: two workers never
    get the same row."""
    taken = s.scalars(
        update(PrReviewQueue)
        .where(PrReviewQueue.id == _next().scalar_subquery())
        .values(
            status="claimed", claimed_by=worker, claimed_at=_now(), again=False, attempts=PrReviewQueue.attempts + 1
        )
        .returning(PrReviewQueue.id)
    ).first()
    s.commit()
    if taken is None:
        return None
    row = s.get(PrReviewQueue, taken)
    if row is not None:
        s.refresh(row)
    return row


def finish(s: Session, item_id: int) -> bool:
    """The review is over: the row goes, unless the PR was asked for again meanwhile, when it goes back to the end of the queue.
    True when it was put back."""
    row = s.get(PrReviewQueue, item_id)
    if row is None:
        return False
    if row.again:
        row.status, row.claimed_by, row.claimed_at, row.again, row.attempts = "queued", "", None, False, 0
        row.enqueued = _now()
        s.commit()
        return True
    s.execute(delete(PrReviewQueue).where(PrReviewQueue.id == item_id))
    s.commit()
    return False


def release(s: Session, item_id: int) -> None:
    """The worker could not do it (an error outside the review): back in the queue for another try, or dropped after MAX_ATTEMPTS."""
    row = s.get(PrReviewQueue, item_id)
    if row is None:
        return
    if row.attempts >= MAX_ATTEMPTS and not row.again:
        s.execute(delete(PrReviewQueue).where(PrReviewQueue.id == item_id))
    else:
        row.status, row.claimed_by, row.claimed_at, row.again = "queued", "", None, False
    s.commit()


def waiting(s: Session) -> int:
    """How many PRs a worker could take now."""
    cutoff = _now() - LEASE
    return int(
        s.scalar(
            select(func.count())
            .select_from(PrReviewQueue)
            .where(
                (PrReviewQueue.status == "queued")
                | ((PrReviewQueue.status == "claimed") & (PrReviewQueue.claimed_at < cutoff))
            )
        )
        or 0
    )


def ahead_of(s: Session, repo: str, number: int) -> int:
    """How many PRs a worker takes before this one (0: next)."""
    row = s.scalar(select(PrReviewQueue).where(PrReviewQueue.repo == repo, PrReviewQueue.number == number))
    if row is None:
        return 0
    return int(
        s.scalar(
            select(func.count())
            .select_from(PrReviewQueue)
            .where(
                PrReviewQueue.status == "queued",
                (PrReviewQueue.enqueued < row.enqueued)
                | ((PrReviewQueue.enqueued == row.enqueued) & (PrReviewQueue.id < row.id)),
            )
        )
        or 0
    )


def listing(s: Session) -> list[PrReviewQueue]:
    return list(s.scalars(select(PrReviewQueue).order_by(PrReviewQueue.enqueued, PrReviewQueue.id)))
