"""How likely a review is to be given each model and thinking effort, from what earlier reviews found with them.

An arm is a model and the effort it was set to. Its worth is its score per million tokens over the first reviews it answered in the last
`WINDOW_DAYS`. The score counts the posted findings whose code changed before the merge, weighted by severity (`SEVERITY`), leaving out any
judged untrue; the tokens are everything the review's runs used, in and out. A review counts only once that is known: its pull request is
merged, and the review data store (`reviewdata/`) has collected, judged and read the fate of its findings. A higher effort needs no charge of
its own, as its tokens are in the measure. An arm's weight is drawn towards the average of the arms with data while it has few reviews
(`PRIOR_RUNS`), an arm with none has exactly the average, and with no data at all every arm is equal. No arm falls below `FLOOR` of the
average, so each keeps being tried and can recover. A review is all its reviewer runs (its passes and groups), and counts for an arm only
when one arm answered them all. Follow-up reviews are not counted: they are asked a narrower question. Neither is a review that was never
to be posted (a dry run)."""

import datetime
import json
import logging
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent.models import AgentRun, PrReview, RdItem, RdPr, RunEvent

log = logging.getLogger(__name__)

TEMPLATE_NAME = "github.pr-review"
SEVERITY = {"nit": 0.25, "low": 1.0, "medium": 2.0, "high": 4.0}  # a finding with none recorded counts as low
ACTED = (
    "lines",
    "symbol",
)  # `rd_items.acted` of a finding whose code changed; "none" did not; "" and "unknown" are not known
REVIEWER = "strata-agent"  # the login our reviews are posted under
UNJUDGED = ("", "error")  # `rd_items.cls` before the judge has answered, or when it could not
PUBLISHED = (
    "posted",
    "clean",
    "all_held",
)  # `pr_reviews.detail` of a review that was for the pull request, not a dry run
PRIOR_RUNS = 20
FLOOR = 0.1
WINDOW_DAYS = 14
TTL_S = 900.0
CHUNK = 500

Arm = tuple[str, str]  # model, effort


@dataclass(frozen=True)
class Seen:
    runs: int = 0  # reviews
    score: float = 0.0  # acted-on findings, weighted by severity
    tokens: int = 0

    @property
    def per_review(self) -> float:
        return self.score / self.runs if self.runs else 0.0

    @property
    def per_mtok(self) -> float:
        return self.score * 1e6 / self.tokens if self.tokens else 0.0


def agent_efforts(choices: Iterable[str]) -> list[str]:
    """Effort settings as the agents are set: `none` and the model's own (empty) are their least, `low`; each once, in order."""
    return list(dict.fromkeys("low" if c in ("", "none") else c for c in choices))


def weights(arms: Sequence[Arm], seen: Mapping[Arm, Seen]) -> list[float]:
    """The weight of each of `arms`. The average they are drawn towards is over every arm seen, not only these, so a choice between one
    known arm and one unknown still compares the known one with the rest."""
    values = {a: s.per_mtok for a, s in seen.items() if s.runs}
    average = sum(values.values()) / len(values) if values else 0.0
    if average <= 0:
        return [1.0] * len(arms)
    out: list[float] = []
    for arm in arms:
        got = seen.get(arm, Seen())
        value = (got.runs * values.get(arm, 0.0) + PRIOR_RUNS * average) / (got.runs + PRIOR_RUNS)
        out.append(max(value, FLOOR * average))
    return out


def history(s: Session, *, days: int = WINDOW_DAYS) -> dict[Arm, Seen]:
    """What the first reviews of the last `days` scored and used, by the model and effort that answered them."""
    since = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=days)
    rows = s.execute(
        select(
            AgentRun.id,
            AgentRun.pipeline_run_id,
            AgentRun.status,
            AgentRun.spec_json,
            AgentRun.tokens_in,
            AgentRun.tokens_out,
        ).where(AgentRun.template_name == TEMPLATE_NAME, AgentRun.created >= since)
    ).all()
    runs: dict[int, list[int]] = {}  # a review (its pipeline run) to its reviewer runs
    tokens: dict[int, int] = {}
    done: set[int] = set()  # reviews with a reviewer run that finished
    for run_id, review, status, spec, tokens_in, tokens_out in rows:
        context = cast(dict[str, Any], json.loads(spec).get("context") or {})
        if review is None or context.get("followup"):
            continue
        runs.setdefault(review, []).append(run_id)
        tokens[review] = tokens.get(review, 0) + tokens_in + tokens_out  # a pass that failed used them too
        if status == "done":
            done.add(review)
    scores = _scores(s, [review for review in runs if review in done])
    arms: dict[int, set[Arm]] = {}
    of_run = {run_id: review for review in scores for run_id in runs[review]}
    for arm, run_id in _answered(s, list(of_run)):
        arms.setdefault(of_run[run_id], set()).add(arm)
    tally: dict[Arm, Seen] = {}
    for review, used in arms.items():
        if len(used) == 1:  # a review split between arms says nothing about either
            arm = next(iter(used))
            got = tally.get(arm, Seen())
            tally[arm] = Seen(got.runs + 1, got.score + scores[review], got.tokens + tokens[review])
    return tally


def _scores(s: Session, reviews: list[int]) -> dict[int, float]:
    """The score of each of `reviews` (pipeline run ids) whose outcome is known."""
    out: dict[int, float] = {}
    for start in range(0, len(reviews), CHUNK):
        known = s.execute(
            select(PrReview.pipeline_run_id, PrReview.github_review_id, PrReview.findings_posted)
            .join(RdPr, (RdPr.repo == PrReview.repo) & (RdPr.number == PrReview.number))
            .where(
                PrReview.pipeline_run_id.in_(reviews[start : start + CHUNK]),
                PrReview.status == "done",
                PrReview.detail.in_(PUBLISHED),
                RdPr.truncated.is_(False),
                RdPr.state == "MERGED",
                RdPr.collected >= PrReview.updated,  # collected since the review was posted
            )
        ).all()
        posted = [review_id for _, review_id, _ in known if review_id is not None]
        items: dict[int, list[tuple[str, str, str, str]]] = {}
        for review_id, cls, severity, valid, acted in s.execute(
            select(RdItem.github_review_id, RdItem.cls, RdItem.severity, RdItem.valid, RdItem.acted).where(
                RdItem.github_review_id.in_(posted), RdItem.reviewer == REVIEWER, RdItem.kind == "inline"
            )
        ).all():
            items.setdefault(cast(int, review_id), []).append((cls, severity, valid, acted))
        for review, review_id, findings_posted in known:
            left = items.get(review_id, []) if review_id is not None else []
            if len(left) < findings_posted:
                continue  # it posted findings the store does not hold as inline comments
            if any(
                cls in UNJUDGED or (cls == "finding" and acted not in (*ACTED, "none")) for cls, _, _, acted in left
            ):
                continue  # not judged, or its fate not read yet
            out[cast(int, review)] = sum(
                SEVERITY.get(severity, 1.0)
                for cls, severity, valid, acted in left
                if cls == "finding" and acted in ACTED and valid != "no"
            )
    return out


def _answered(s: Session, run_ids: list[int]) -> Iterable[tuple[Arm, int]]:
    for start in range(0, len(run_ids), CHUNK):
        events = s.execute(
            select(RunEvent.run_id, RunEvent.payload_json)
            .where(RunEvent.run_id.in_(run_ids[start : start + CHUNK]), RunEvent.kind == "llm_response")
            .order_by(RunEvent.id)
        ).all()
        last: dict[int, str] = {run_id: payload for run_id, payload in events}  # noqa: C416 - rows are not typed as pairs
        for run_id, payload in last.items():
            got = cast(dict[str, Any], json.loads(payload))
            if got.get("resolved_model") and got.get("reasoning_effort"):
                yield (str(got["resolved_model"]), str(got["reasoning_effort"])), run_id


def table(
    members: Sequence[tuple[str, str | None]], efforts: Sequence[str], seen: Mapping[Arm, Seen]
) -> list[tuple[str, str, int, float, float, float]]:
    """(model, effort, reviews seen, score a review, score per million tokens, chance) of each arm of a group whose plans have as much left as each other: the
    member is drawn by the mean weight of its efforts, then the effort by its weight. `members` are (model, its own effort or None)."""
    by_member = [[(m, e) for e in ([own] if own else list(efforts))] for m, own in members]
    drawn = [weights(arms, seen) for arms in by_member]
    total = sum(sum(w) / len(w) for w in drawn)
    return [
        (model, effort, got.runs, got.per_review, got.per_mtok, sum(w) / len(w) / total * weight / sum(w))
        for arms, w in zip(by_member, drawn, strict=True)
        for (model, effort), weight in zip(arms, w, strict=True)
        for got in [seen.get((model, effort), Seen())]
    ]


class Odds:
    """`weights` over the database's history, read at most every `TTL_S`. A history that cannot be read makes the draw equal, not the review fail."""

    def __init__(self, sessions: Callable[[], AbstractContextManager[Session]]) -> None:
        self.sessions = sessions
        self._lock = threading.Lock()
        self._seen: dict[Arm, Seen] = {}
        self._at: float | None = None

    def __call__(self, arms: Sequence[Arm]) -> list[float]:
        with self._lock:
            if self._at is None or time.monotonic() - self._at > TTL_S:
                try:
                    with self.sessions() as s:
                        self._seen = history(s)
                except Exception:
                    log.warning("could not read what earlier reviews found: the draw is equal", exc_info=True)
                    self._seen = {}
                self._at = time.monotonic()
            return weights(arms, self._seen)
