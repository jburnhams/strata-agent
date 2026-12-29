"""Faults browsers report: the one collector for every app (strata-react's `startClientLog`).

The proxy sends a site's `/_events` here. Events arrive already grouped and scrubbed; this merges them into one row per
app and fingerprint, so a fault seen on five tablets is one line with a count. A batch id is kept for a fortnight so a
repeat is not counted twice, and the number of rows is capped so a broken page cannot fill the database."""

import datetime
from typing import Annotated, Literal

from pydantic import Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent.models import ClientEvent, ClientEventBatch

MAX_ROWS = 5000
BATCH_KEPT = datetime.timedelta(days=14)

Kind = Literal["event", "warning", "error", "rejection", "reported", "http", "network", "slow", "stalled"]
Status = Literal["open", "resolved"]


class TrailIn(ApiModel):
    at: str = Field(max_length=40)
    request: str = Field(max_length=600)
    status: int | None = None
    ms: float = Field(allow_inf_nan=False)


class SampleIn(ApiModel):
    page: str = Field(max_length=600)
    stack: str | None = Field(default=None, max_length=2500)
    status: int | None = None
    ms: float | None = Field(default=None, allow_inf_nan=False)
    trail: Annotated[list[TrailIn], Field(max_length=20)]  # required, so the schema is one for in and out


class GroupIn(ApiModel):
    fingerprint: str = Field(min_length=1, max_length=700)
    kind: Kind
    message: str = Field(max_length=600)
    count: int = Field(ge=1, le=100_000)
    first: datetime.datetime
    last: datetime.datetime
    sample: SampleIn


class BatchIn(ApiModel):
    id: str = Field(min_length=8, max_length=32)
    app: str = Field(min_length=1, max_length=60)
    version: str | None = Field(default=None, max_length=60)
    agent: str = Field(max_length=1000)
    sent_at: datetime.datetime = Field(alias="sentAt")
    dropped: int = 0
    events: Annotated[list[GroupIn], Field(max_length=60)]


class ClientEventOut(ApiModel):
    id: int
    app: str
    kind: str
    message: str
    count: int
    first_seen: datetime.datetime
    last_seen: datetime.datetime
    version: str | None
    agent: str
    sample: SampleIn
    status: Status


class ClientEventUpdateIn(ApiModel):
    status: Status


def _utc(at: datetime.datetime) -> datetime.datetime:
    return at.replace(tzinfo=datetime.UTC) if at.tzinfo is None else at.astimezone(datetime.UTC)


def _out(row: ClientEvent) -> ClientEventOut:
    return ClientEventOut(
        id=row.id,
        app=row.app,
        kind=row.kind,
        message=row.message,
        count=row.count,
        first_seen=_utc(row.first_seen),
        last_seen=_utc(row.last_seen),
        version=row.version,
        agent=row.agent,
        sample=SampleIn.model_validate_json(row.sample_json),
        status="resolved" if row.status == "resolved" else "open",
    )


def record(s: Session, batch: BatchIn, now: datetime.datetime | None = None) -> None:
    """`_record`, once more if another request inserted the same batch or fault between the look and the write."""
    try:
        _record(s, batch, now)
    except IntegrityError:
        s.rollback()
        _record(s, batch, now)


def _trim(s: Session, keep: list[int]) -> None:
    """Back to the cap, dropping the longest-unseen rows, resolved ones first: a full table must still hear new faults.
    Done after the batch is merged, so it never drops a row the batch adds to, and whatever a race left over goes too."""
    s.flush()
    over = (s.scalar(select(func.count()).select_from(ClientEvent)) or 0) - MAX_ROWS
    if over > 0:
        oldest = select(ClientEvent).where(ClientEvent.id.not_in(keep))
        order = ((ClientEvent.status != "resolved"), ClientEvent.last_seen, ClientEvent.id)
        for row in s.scalars(oldest.order_by(*order).limit(over)):
            s.delete(row)


def _record(s: Session, batch: BatchIn, now: datetime.datetime | None) -> None:
    """Counts a batch once. A device's clock may be wrong, so its times are moved by how far `sent_at` is from ours."""
    now = now or datetime.datetime.now(datetime.UTC)
    if s.get(ClientEventBatch, batch.id) is not None:
        return
    s.add(ClientEventBatch(id=batch.id, received=now))
    s.execute(delete(ClientEventBatch).where(ClientEventBatch.received < now - BATCH_KEPT))
    skew = now - _utc(batch.sent_at)
    touched: list[ClientEvent] = []
    for group in batch.events:
        row = s.scalar(
            select(ClientEvent).where(ClientEvent.app == batch.app, ClientEvent.fingerprint == group.fingerprint)
        )
        first, last = min(_utc(group.first) + skew, now), min(_utc(group.last) + skew, now)
        sample = group.sample.model_dump_json()
        if row is None:
            row = ClientEvent(
                app=batch.app,
                fingerprint=group.fingerprint,
                kind=group.kind,
                message=group.message,
                count=group.count,
                first_seen=first,
                last_seen=last,
                version=batch.version,
                agent=batch.agent[:300],
                sample_json=sample,
            )
            s.add(row)
            touched.append(row)
            continue
        touched.append(row)
        row.count += group.count
        row.first_seen = min(_utc(row.first_seen), first)
        # A batch kept offline may be older than what is here: only something newer changes the sample or reopens.
        if last > _utc(row.last_seen):
            row.last_seen = last
            row.version, row.agent, row.sample_json = batch.version, batch.agent[:300], sample
            row.status = "open"  # seen again: resolved was wrong, or the old build is still out there
    s.flush()
    _trim(s, [row.id for row in touched])
    s.commit()


def recent(s: Session, app: str | None = None, limit: int = 200, kind: str | None = None) -> list[ClientEventOut]:
    query = select(ClientEvent).order_by(ClientEvent.last_seen.desc()).limit(limit)
    if app:
        query = query.where(ClientEvent.app == app)
    if kind:
        query = query.where(ClientEvent.kind == kind)
    return [_out(row) for row in s.scalars(query)]


def set_status(s: Session, event_id: int, status: Status) -> ClientEventOut | None:
    row = s.get(ClientEvent, event_id)
    if row is None:
        return None
    row.status = status
    s.commit()
    return _out(row)
