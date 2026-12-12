"""Keyset paging for a list that can be sorted by any column: one cursor, the shared `Page` shape.

`strata_python.contracts.Page` is the common answer of the strata apps' lists (`items`, an opaque `next` cursor, a `total` when counted). A
cursor, not an offset, so rows added or changed while a person pages through do not repeat or vanish. The id-only cursors of `page_runs` and
`page_problems` cover a list that is always newest first; this one covers a list the reader sorts (`sort` and `order`), so the cursor carries the
sort value as well as the id: the next page is the rows after `(value, id)` in the order asked for. (A candidate to move into strata-python.)"""

import base64
import datetime
import json
from collections.abc import Callable
from typing import Any, TypeVar

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session
from strata_python.contracts import Page

T = TypeVar("T")


def encode_cursor(value: Any, row_id: int) -> str:
    """An opaque cursor for the row with sort value `value` (a number, text or time) and id `row_id`."""
    if isinstance(value, datetime.datetime):
        payload: dict[str, Any] = {"t": "dt", "v": value.isoformat(), "id": row_id}
    elif isinstance(value, (int, float)):
        payload = {"t": "n", "v": value, "id": row_id}
    else:
        payload = {"t": "s", "v": str(value), "id": row_id}
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()


def decode_cursor(cursor: str) -> tuple[Any, int]:
    """`(sort value, id)` of an `encode_cursor`; ValueError for anything else (a hand-made or stale cursor)."""
    try:
        payload = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        value, row_id = payload["v"], int(payload["id"])
        if payload["t"] == "dt":
            value = datetime.datetime.fromisoformat(value)
        elif payload["t"] not in ("n", "s"):
            raise ValueError(payload["t"])
    except (ValueError, KeyError, TypeError) as e:
        raise ValueError("not a cursor this list gave out") from e
    return value, row_id


def keyset_page(
    s: Session,
    query: Any,  # a Select
    *,
    sort: Any,  # a column or expression
    row_id: Any,  # the id column
    descending: bool,
    after: str | None,
    limit: int,
    make: Callable[[Any], T],
    sort_value: Callable[[T], Any],
    id_of: Callable[[T], int],
    total: int | None = None,
) -> Page[T]:
    """One page of `query` ordered by `sort` then `row_id` (both the way `descending` says), after the cursor `after`.

    `sort` must not be NULL in any row (coalesce it in the query). `make` turns a result row into an item; `sort_value` and `id_of` read the
    item back for the next cursor. One extra row is read to know whether there is a next page."""
    if after is not None:
        value, last_id = decode_cursor(after)
        if descending:
            query = query.where(or_(sort < value, and_(sort == value, row_id < last_id)))
        else:
            query = query.where(or_(sort > value, and_(sort == value, row_id > last_id)))
    order = (sort.desc(), row_id.desc()) if descending else (sort.asc(), row_id.asc())
    rows = list(s.execute(query.order_by(*order).limit(limit + 1)).all())
    items = [make(r) for r in rows[:limit]]
    nxt = encode_cursor(sort_value(items[-1]), id_of(items[-1])) if len(rows) > limit and items else None
    return Page(items=items, next=nxt, total=total)
