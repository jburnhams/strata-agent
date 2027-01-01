"""The review queue: the poll adds pull requests, workers take them (docs/review.md, "The review queue").

A row is a pull request, not a head: whoever takes it reviews the head the PR has then (`dispatcher.review_pr` fetches it and checks
again whether it is wanted), so a push while a PR waits changes nothing, and a push while it is being reviewed (`again`) puts it back
at the end when that review is over. A claim is a lease: a worker that dies leaves its row claimed, and once the lease has lapsed any
worker takes it again."""

import datetime
import logging
import threading
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from typing import Any

from sqlalchemy import ColumnElement, Select, delete, func, select, update
from sqlalchemy.orm import Session

from strataagent.models import PrReviewQueue

log = logging.getLogger(__name__)

# A claim is renewed every HEARTBEAT while its review runs; one not renewed for LEASE belongs to a slot that died (a restart, a reboot, a
# kill), and any slot takes the PR again, carrying on its review from where it stopped.
LEASE = datetime.timedelta(minutes=10)
HEARTBEAT = 60.0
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


def _free() -> ColumnElement[bool]:
    """A row a worker may take now: queued and due, or claimed by a slot whose lease lapsed."""
    return (
        (PrReviewQueue.status == "queued") & (PrReviewQueue.not_before.is_(None) | (PrReviewQueue.not_before <= _now()))
    ) | ((PrReviewQueue.status == "claimed") & (PrReviewQueue.claimed_at < _now() - LEASE))


def _next() -> Select[Any]:
    return (
        select(PrReviewQueue.id)
        .where(_free())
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
            status="claimed",
            claimed_by=worker,
            claimed_at=_now(),
            not_before=None,
            attempts=PrReviewQueue.attempts + 1,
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


def park(s: Session, item_id: int, until: datetime.datetime) -> None:
    """The review is waiting for plan allowance: give the slot back and leave the PR until then. `attempts` stays at one, so the
    take that follows knows an earlier one did not finish."""
    row = s.get(PrReviewQueue, item_id)
    if row is None:
        return
    row.status, row.claimed_by, row.claimed_at, row.not_before, row.attempts = "queued", "", None, until, 1
    s.commit()


def release(s: Session, item_id: int) -> None:
    """The worker could not do it (an error outside the review): back in the queue for another try, or dropped after MAX_ATTEMPTS."""
    row = s.get(PrReviewQueue, item_id)
    if row is None:
        return
    if row.attempts >= MAX_ATTEMPTS and not row.again:
        s.execute(delete(PrReviewQueue).where(PrReviewQueue.id == item_id))
    else:
        row.status, row.claimed_by, row.claimed_at = (
            "queued",
            "",
            None,
        )  # `again` stays: the push is still to be reviewed
    s.commit()


def requeue(s: Session, item_id: int) -> None:
    """Put a taken PR back at the end without counting the take (it was not tried: the PR is still being pushed to)."""
    row = s.get(PrReviewQueue, item_id)
    if row is None:
        return
    row.status, row.claimed_by, row.claimed_at, row.enqueued = "queued", "", None, _now()
    row.attempts = max(0, row.attempts - 1)
    s.commit()


def waiting(s: Session) -> int:
    """How many PRs a worker could take now."""
    return int(s.scalar(select(func.count()).select_from(PrReviewQueue).where(_free())) or 0)


def claimed(s: Session) -> int:
    """How many PRs a worker has now (a lapsed claim is waiting again, not claimed)."""
    cutoff = _now() - LEASE
    return int(
        s.scalar(
            select(func.count())
            .select_from(PrReviewQueue)
            .where(PrReviewQueue.status == "claimed", PrReviewQueue.claimed_at >= cutoff)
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


def renew(s: Session, item_id: int, worker: str) -> bool:
    """Say the slot is alive: push the lease out. False when the row is no longer this worker's (taken over after a lapse, or gone)."""
    taken = s.scalars(
        update(PrReviewQueue)
        .where(PrReviewQueue.id == item_id, PrReviewQueue.claimed_by == worker, PrReviewQueue.status == "claimed")
        .values(claimed_at=_now())
        .returning(PrReviewQueue.id)
    ).first()
    s.commit()
    return taken is not None


@contextmanager
def heartbeat(
    session_factory: Callable[[], AbstractContextManager[Session]] | None,
    item_id: int,
    worker: str,
    every: float = HEARTBEAT,
) -> Generator[None]:
    """Keep the claim alive while the body runs, from a thread with a session of its own (none without a `session_factory`: the claim
    then lapses after LEASE, which suits only a short body, as in tests)."""
    stop = threading.Event()
    thread: threading.Thread | None = None
    if session_factory is not None:
        factory = session_factory

        def beat() -> None:
            while not stop.wait(every):
                try:
                    with factory() as own:
                        renew(own, item_id, worker)
                except Exception as e:  # a missed beat is made up by the next; a lapse is recovered from
                    log.warning("could not renew the claim on queue item %s: %s", item_id, e)

        thread = threading.Thread(target=beat, name=f"queue-heartbeat-{item_id}", daemon=True)
        thread.start()
    try:
        yield
    finally:
        stop.set()
        if thread is not None:
            thread.join(timeout=5)
