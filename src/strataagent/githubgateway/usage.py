"""Who spends the allowance: counts by hour, caller and route, held in memory and added to the database every minute."""

import datetime
import logging
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent.models import GithubUsage

log = logging.getLogger(__name__)

Key = tuple[datetime.datetime, str, str, str]  # hour, caller, resource, route


@dataclass
class Count:
    requests: int = 0
    cached: int = 0  # answered without spending allowance (from memory, or a 304)
    refused: int = 0
    cost: int = 0

    def add(self, other: "Count") -> None:
        self.requests += other.requests
        self.cached += other.cached
        self.refused += other.refused
        self.cost += other.cost


class Usage:
    def __init__(self) -> None:
        self.counts: dict[Key, Count] = {}
        self.lock = threading.Lock()

    def record(
        self, caller: str, resource: str, route: str, *, cost: int = 0, cached: bool = False, refused: bool = False
    ) -> None:
        hour = datetime.datetime.now(datetime.UTC).replace(minute=0, second=0, microsecond=0)
        one = Count(1, int(cached), int(refused), cost)
        with self.lock:
            self.counts.setdefault((hour, caller[:200], resource, route), Count()).add(one)

    def flush(self, sessions: Callable[[], AbstractContextManager[Session]]) -> None:
        with self.lock:
            counts, self.counts = self.counts, {}
        if not counts:
            return
        try:
            with sessions() as s:
                for (hour, caller, resource, route), c in counts.items():
                    row = s.scalars(
                        select(GithubUsage).where(
                            GithubUsage.hour == hour,
                            GithubUsage.caller == caller,
                            GithubUsage.resource == resource,
                            GithubUsage.route == route,
                        )
                    ).one_or_none()
                    if row is None:
                        s.add(GithubUsage(hour, caller, resource, route, c.requests, c.cached, c.refused, c.cost))
                    else:
                        row.requests += c.requests
                        row.cached += c.cached
                        row.refused += c.refused
                        row.cost += c.cost
                s.commit()
        except Exception as e:  # the gateway must keep answering with the database down
            log.warning("could not store GitHub usage: %s", e)
            with self.lock:
                for key, c in counts.items():
                    self.counts.setdefault(key, Count()).add(c)


def report(s: Session, since: datetime.datetime, by: str) -> list[tuple[str, Count]]:
    """Totals since `since` grouped `by` "caller", "route" or "hour", the costliest first (hours in order)."""
    out: dict[str, Count] = {}
    for row in s.scalars(select(GithubUsage).where(GithubUsage.hour >= since)):
        key = {"caller": row.caller, "route": f"{row.resource} {row.route}", "hour": f"{row.hour:%m-%d %H:00}"}[by]
        out.setdefault(f"{key} [{row.resource}]" if by != "route" else key, Count()).add(
            Count(row.requests, row.cached, row.refused, row.cost)
        )
    return sorted(out.items(), key=(lambda kv: kv[0]) if by == "hour" else (lambda kv: (-kv[1].cost, -kv[1].requests)))
