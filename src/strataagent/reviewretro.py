"""Which finished PR reviews get an after-run retrospective (`retrospective.analyse`), picked from what the runs themselves show.

The PR review agent is run on every pull request (1,500+ runs in a fortnight), so a retrospective on each would be mostly the same few
complaints again. A first sample of 61 reviews (2026-12-19, errors first) showed which runs are worth reading:

- a run with tool errors files about twice the reports of one without, and more of them serious;
- failed runs file few reports but the ones nobody else files (the provider's quota and API errors);
- the common themes (`ReadFile` line forms, `Grep`, `Complete` refusals) saturate: another run showing the same error text adds nothing.

So a review is picked when, in this order: it failed or ran out of budget; it had a tool error whose signature (the tool and the error text
with numbers and quoted parts removed) no earlier analysed review had; or a small random share of the rest (to find what errors do not show).
At most `review_retrospect_per_day` analyses are made per 24 hours, and the worker does at most `PER_PASS` per pass, on a thread of its own: a
retrospective is a model call and must not hold the pass.

The model is `review_retrospect_model` (free group by default); the analysis and its problem reports are the ordinary ones, so they are
grouped by `reportclusters` with the rest. A report of a pick carries the pull-request review as its run (`ProblemReport.template_name`
`github.pr-review`)."""

import datetime
import hashlib
import json
import logging
import re
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import engine, llm, retrospective, settings
from strataagent.models import AgentRun, RunEvent

logger = logging.getLogger(__name__)

TEMPLATE = "github.pr-review"
RECENT_DAYS = 3  # a review older than this is not picked (its record is the same, but the tools may have changed since)
SEEN_DAYS = 14  # an error signature seen in an analysed review this recently is not new
PER_PASS = 5
INTERVAL_S = 300.0  # at most one look at the candidates this often

_QUOTED = re.compile(r"""(['"`]).*?\1""")
_NUMBER = re.compile(r"\d+")


def signature(tool: str, text: str) -> str:
    """The tool and its error text with quoted parts and numbers removed, cut short: two runs that hit the same refusal match."""
    body = _NUMBER.sub("#", _QUOTED.sub("_", text)).strip().lower()
    return f"{tool}: {body[:80]}"


def signatures(s: Session, run_ids: list[int]) -> dict[int, set[str]]:
    """The error signatures of each run (tool results the tool marked as errors); runs without any are left out."""
    out: dict[int, set[str]] = {}
    if not run_ids:
        return out
    # The cheap test is in the database; only the rows that look like errors are parsed.
    events = select(RunEvent).where(
        RunEvent.run_id.in_(run_ids),
        RunEvent.kind == "tool_result",
        RunEvent.payload_json.contains('"is_error": true') | RunEvent.payload_json.contains('"is_error":true'),
    )
    for ev in s.scalars(events):
        p = cast(dict[str, Any], json.loads(ev.payload_json))
        if p.get("is_error"):
            out.setdefault(ev.run_id, set()).add(signature(str(p.get("name")), str(p.get("text"))))
    return out


_context_of: dict[
    int, int | None
] = {}  # analysis run id -> the run it analysed; an analysis's spec never changes, so it is parsed once


def _analysed_ids(s: Session, since: datetime.datetime, known: dict[int, int | None]) -> list[int]:
    """The PR reviews analysed since `since`. Only ids and dates are read for the window; the spec of an analysis (it carries a transcript
    of up to 24,000 characters) is read once per analysis (`known`: analysis run id -> the run it analysed, kept by the worker step; an analysis's spec never changes), not on every pass; a manual retrospective of
    another kind of run is not counted."""
    window = list(
        s.execute(
            select(AgentRun.id).where(AgentRun.template_name == retrospective.TEMPLATE, AgentRun.created >= since)
        ).scalars()
    )
    for run_id in [i for i in window if i not in known]:
        spec = s.scalar(select(AgentRun.spec_json).where(AgentRun.id == run_id))
        analysed = cast(dict[str, Any], json.loads(spec or "{}").get("context") or {}).get("analysed_run")
        known[run_id] = analysed if isinstance(analysed, int) else None
    ids = [a for i in window if (a := known.get(i)) is not None]
    if not ids:
        return []
    reviews = set(s.scalars(select(AgentRun.id).where(AgentRun.id.in_(ids), AgentRun.template_name == TEMPLATE)))
    return [i for i in ids if i in reviews]


def randomly(run_id: int, percent: int) -> bool:
    """Whether the run is in the random share (a hash of its id, so a run is in or out for good)."""
    return int.from_bytes(hashlib.sha256(f"retro:{run_id}".encode()).digest()[:4], "big") % 100 < percent


def pick(
    s: Session,
    *,
    now: datetime.datetime | None = None,
    per_day: int | None = None,
    random_percent: int | None = None,
    known: dict[int, int | None] | None = None,
) -> list[tuple[int, str]]:
    """The finished reviews to analyse now, as (run id, why), the most worth reading first, at most what is left of today's allowance."""
    now = now or datetime.datetime.now(datetime.UTC)
    known = {} if known is None else known
    per_day = settings.review_retrospect_per_day() if per_day is None else per_day
    percent = settings.review_retrospect_random() if random_percent is None else random_percent
    done_today = len(_analysed_ids(s, now - datetime.timedelta(days=1), known))
    room = per_day - done_today
    if room <= 0:
        return []
    window = _analysed_ids(
        s, now - datetime.timedelta(days=max(SEEN_DAYS, RECENT_DAYS)), known
    )  # read once for the three uses below
    analysed = set(window)
    # Only the id and status of each candidate: a review's spec holds its whole diff.
    rows = s.execute(
        select(AgentRun.id, AgentRun.status)
        .where(
            AgentRun.template_name == TEMPLATE,
            AgentRun.status.in_(engine.TERMINAL_STATUSES),
            AgentRun.created >= now - datetime.timedelta(days=RECENT_DAYS),
        )
        .order_by(AgentRun.id.desc())
    ).all()
    candidates = [(i, status) for i, status in rows if i not in analysed]
    seen: set[str] = set()
    for sigs in signatures(s, window).values():
        seen |= sigs
    errors = signatures(s, [i for i, _ in candidates])
    failed = [(i, f"ended {status}") for i, status in candidates if status in ("failed", "budget_exhausted")]
    chosen = {i for i, _ in failed}
    novel: list[tuple[int, str]] = []
    claimed: set[str] = set()  # two picks of this pass with the same new signature are one pick
    for i, _ in candidates:
        fresh = errors.get(i, set()) - seen - claimed
        if i not in chosen and fresh:
            novel.append((i, f"new error: {sorted(fresh)[0]}"))
            claimed |= fresh
            chosen.add(i)
    # Most errors first among the new ones: those are the runs that struggled the most.
    novel.sort(key=lambda t: -len(errors.get(t[0], ())))
    rest = [(i, "random sample") for i, _ in candidates if i not in chosen and randomly(i, percent)]
    return [*failed, *novel, *rest][:room]


class AutoRetrospect:
    """What the worker runs at the end of each pass: analyse the reviews `pick` chooses, a few at a time, on a thread of its own (each is a model
    call), looking at the candidates at most every `INTERVAL_S`. A failure (the model service is down) is logged and waited out."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        session_factory: Callable[[], AbstractContextManager[Session]] | None = None,
        backoff_s: float = 600.0,
    ) -> None:
        import time

        self.clock = clock or time.monotonic
        self.session_factory = session_factory
        self.backoff_s = backoff_s
        self.next_at = 0.0
        self.known: dict[int, int | None] = {}  # what each analysis analysed, parsed once (`pick`)
        self.thread: threading.Thread | None = None

    def _work(self, s: Session, client: llm.LlmClient) -> list[int]:
        done: list[int] = []
        try:
            for run_id, why in pick(s, known=self.known)[:PER_PASS]:
                found = retrospective.analyse(s, run_id, client=client, model=settings.review_retrospect_model())
                logger.info("retrospective on review run %d (%s): %d reports", run_id, why, len(found))
                done.append(run_id)
        except Exception:  # a model service that is down must not stop the worker
            logger.exception("review retrospectives failed; trying again in %d s", int(self.backoff_s))
            s.rollback()
            self.next_at = self.clock() + self.backoff_s
        return done

    def _in_background(self, client: llm.LlmClient) -> None:
        factory = cast(Callable[[], AbstractContextManager[Session]], self.session_factory)
        try:
            with factory() as s:
                self._work(s, client)
        except Exception:
            logger.exception(
                "review retrospectives could not open a session; trying again in %d s", int(self.backoff_s)
            )
            self.next_at = self.clock() + self.backoff_s

    def __call__(self, s: Session, client: llm.LlmClient | None) -> list[int]:
        if client is None or not settings.review_retrospect() or self.clock() < self.next_at:
            return []
        self.next_at = self.clock() + INTERVAL_S
        if self.session_factory is None:
            return self._work(s, client)
        if self.thread is not None and self.thread.is_alive():
            return []
        self.thread = threading.Thread(
            target=self._in_background, args=(client,), name="review-retrospect", daemon=True
        )
        self.thread.start()
        return []
