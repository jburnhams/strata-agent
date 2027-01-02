"""How likely a review is to be given each model and thinking effort, from what earlier reviews found with them.

An arm is a model and the effort it was set to. Its worth is its score per effective dollar over the first reviews it answered in the last
`WINDOW_DAYS`. The score counts the posted findings whose code changed before the merge, weighted by severity (`SEVERITY`), leaving out any
judged untrue; the cost is what everything the review's runs used was worth in money paid: its list price over what a dollar of the plan
buys (`planvalue.py`), at today's figures, so an arm is compared on what it would cost now. A review on a free model, or one whose cost
cannot be worked out, is taken to have cost the average of the reviews of its size. A review counts only once that is known: its pull request is
merged, and the review data store (`reviewdata/`) has collected, judged and read the fate of its findings. A higher effort needs no charge of
its own, as its tokens are in the cost.

Arms do not all see the same pull requests: an arm may have had mostly small ones, or served only while the reviewer used fewer tokens. So an
arm's score is set against what all arms together scored per dollar on reviews of the same size (`SIZE_BANDS`, changed lines) on the same day:
its worth is its score over the score expected of its cost there, put back on the scale of score per dollar. A day and size with few
reviews leans on the size alone. Newer reviews count for more: one `HALF_LIFE_DAYS` old counts half.

An arm's weight is blended with its model's record over all efforts while it has few reviews, and that with all reviews together
(`PRIOR_RUNS`); a model with no reviews has exactly the overall figure, and with no data at all every arm is equal. No arm falls below
`FLOOR` of the overall figure, so each keeps being tried and can recover. A review is all its reviewer runs (its passes and groups), and counts for an arm only
when one arm answered them all. Follow-up reviews are not counted: they are asked a narrower question. Neither is a review that was never
to be posted (a dry run)."""

import bisect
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

from strataagent.llm import LlmUsage
from strataagent.models import AgentRun, PrReview, RdItem, RdPr, RdReviewRun, RunEvent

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
PRIOR_RUNS = 20  # in reviews counted by age, which come to less than the reviews themselves
SIZE_BANDS = (100, 500, 2000)  # changed lines at which the next size starts
HALF_LIFE_DAYS = 5.0
RATE_PRIOR = (
    10  # a size and day's rate is drawn to the size's, and that to the overall, as by this many average reviews
)
FLOOR = 0.1
WINDOW_DAYS = 14
TTL_S = 900.0
CHUNK = 500

Arm = tuple[str, str]  # model, effort
Cost = Callable[[str, Sequence[LlmUsage]], float | None]  # the effective dollars a model's calls were worth, if known


@dataclass(frozen=True)
class Outcome:
    """A review whose fate is known."""

    score: float
    band: int  # of the pull request's size
    created: datetime.datetime


@dataclass(frozen=True)
class Seen:
    runs: int = 0  # reviews
    score: float = 0.0  # acted-on findings, weighted by severity
    cost: float = 0.0  # effective dollars, a review of unknown cost counted at its size's average
    weight: float = 0.0  # the reviews, each counted by its age
    adjusted: float = 0.0  # score per effective dollar, against reviews of like size and day; newer count for more

    @property
    def per_review(self) -> float:
        return self.score / self.runs if self.runs else 0.0

    @property
    def per_usd(self) -> float:
        return self.score / self.cost if self.cost else 0.0


def agent_efforts(choices: Iterable[str]) -> list[str]:
    """Effort settings as the agents are set: `none` and the model's own (empty) are their least, `low`; each once, in order."""
    return list(dict.fromkeys("low" if c in ("", "none") else c for c in choices))


def weights(arms: Sequence[Arm], seen: Mapping[Arm, Seen]) -> list[float]:
    """The weight of each of `arms`, blended from what is known at three levels, as little data says little: all reviews together, then
    the arm's model over all its efforts, then the arm itself. A level counts for as much as its reviews do against `PRIOR_RUNS`. The
    overall figure is over every arm seen, not only these, so a choice between one known arm and one unknown still compares the known one
    with the rest."""
    total = sum(s.weight for s in seen.values())
    average = sum(s.weight * s.adjusted for s in seen.values()) / total if total else 0.0
    if average <= 0:
        return [1.0] * len(arms)
    models: dict[str, tuple[float, float]] = {}  # reviews counted by age, and that times their rate
    for (model, _), got in seen.items():
        weight, rated = models.get(model, (0.0, 0.0))
        models[model] = (weight + got.weight, rated + got.weight * got.adjusted)
    out: list[float] = []
    for arm in arms:
        got = seen.get(arm, Seen())
        weight, rated = models.get(arm[0], (0.0, 0.0))
        model_value = (rated + PRIOR_RUNS * average) / (weight + PRIOR_RUNS)
        value = (got.weight * got.adjusted + PRIOR_RUNS * model_value) / (got.weight + PRIOR_RUNS)
        out.append(max(value, FLOOR * average))
    return out


def history(s: Session, cost: Cost, *, days: int = WINDOW_DAYS) -> dict[Arm, Seen]:
    """What the first reviews of the last `days` scored and used, by the model and effort that answered them."""
    since = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=days)
    rows = s.execute(
        select(
            AgentRun.id,
            AgentRun.pipeline_run_id,
            AgentRun.status,
            AgentRun.spec_json,
        ).where(AgentRun.template_name == TEMPLATE_NAME, AgentRun.created >= since)
    ).all()
    runs: dict[int, list[int]] = {}  # a review (its pipeline run) to its reviewer runs
    done: set[int] = set()  # reviews with a reviewer run that finished
    for run_id, review, status, spec in rows:
        context = cast(dict[str, Any], json.loads(spec).get("context") or {})
        if review is None or context.get("followup"):
            continue
        runs.setdefault(review, []).append(run_id)
        if status == "done":
            done.add(review)
    scores = _scores(s, [review for review in runs if review in done])
    arms: dict[int, set[Arm]] = {}
    of_run = {run_id: review for review in scores for run_id in runs[review]}
    calls = _calls(s, list(of_run))  # a pass that failed used them too
    for run_id, got in calls.items():
        answered_by = next((arm for arm, _ in reversed(got) if arm is not None), None)
        if answered_by is not None:
            arms.setdefault(of_run[run_id], set()).add(answered_by)
    answered: list[tuple[Arm, Outcome, float | None]] = []
    for review, used in arms.items():
        if len(used) == 1:  # a review split between arms says nothing about either
            answered.append((next(iter(used)), scores[review], _cost(calls, runs[review], cost)))
    return _tally(answered, datetime.datetime.now(datetime.UTC))


def _cost(
    calls: Mapping[int, list[tuple[Arm | None, dict[str, Any]]]], run_ids: Sequence[int], cost: Cost
) -> float | None:
    """The effective dollars of a review's calls, or None when any of it is not known (or it was free)."""
    by_model: dict[str, list[LlmUsage]] = {}
    for run_id in run_ids:
        for arm, payload in calls.get(run_id, []):
            used = LlmUsage.model_validate(payload.get("usage") or {})
            if used.tokens_in or used.tokens_out:
                by_model.setdefault(str(payload.get("resolved_model") or (arm[0] if arm else "")), []).append(used)
    total = 0.0
    for model, used_by in by_model.items():
        got = cost(model, used_by)
        if got is None:
            return None
        total += got
    return total or None


def _tally(given: Sequence[tuple[Arm, Outcome, float | None]], now: datetime.datetime) -> dict[Arm, Seen]:
    """Each arm's reviews summed, its `adjusted` rate set against all arms' on the same size of pull request and day. A review of
    unknown cost is given the average known cost of its size, or of all sizes where its size has none."""
    known = [(o.band, c) for _, o, c in given if c is not None]
    if not known:
        return {}
    usual = sum(c for _, c in known) / len(known)
    sizes: dict[int, list[float]] = {}
    for band, c in known:
        sizes.setdefault(band, []).append(c)
    answered = [
        (arm, o, c if c is not None else (sum(sizes[o.band]) / len(sizes[o.band]) if o.band in sizes else usual))
        for arm, o, c in given
    ]
    total_score = sum(o.score for _, o, _ in answered)
    total_cost = sum(c for _, _, c in answered)
    overall = total_score / total_cost
    prior = RATE_PRIOR * total_cost / len(answered)
    bands: dict[int, list[float]] = {}  # size: score, cost
    cells: dict[tuple[int, datetime.date], list[float]] = {}
    for _, o, used in answered:
        for got in (bands.setdefault(o.band, [0.0, 0.0]), cells.setdefault((o.band, o.created.date()), [0.0, 0.0])):
            got[0] += o.score
            got[1] += used
    sums: dict[Arm, list[float]] = {}  # runs, score, cost, weight, weighted score, weighted expected score
    for arm, o, used in answered:
        band_score, band_cost = bands[o.band]
        band_rate = (band_score + prior * overall) / (band_cost + prior)
        cell_score, cell_cost = cells[(o.band, o.created.date())]
        rate = (cell_score + prior * band_rate) / (cell_cost + prior)
        age = max(0.0, (now - o.created).total_seconds() / 86400)
        recent = 0.5 ** (age / HALF_LIFE_DAYS)
        sums[arm] = [
            a + b
            for a, b in zip(
                sums.get(arm, [0.0] * 6),
                (1, o.score, used, recent, recent * o.score, recent * used * rate),
                strict=True,
            )
        ]
    return {
        arm: Seen(int(runs), score, used, weight, overall * got / expected if expected else 0.0)
        for arm, (runs, score, used, weight, got, expected) in sums.items()
    }


def _scores(s: Session, reviews: list[int]) -> dict[int, Outcome]:
    """What became of each of `reviews` (pipeline run ids) whose outcome is known."""
    out: dict[int, Outcome] = {}
    for start in range(0, len(reviews), CHUNK):
        known = s.execute(
            select(
                PrReview.pipeline_run_id,
                PrReview.github_review_id,
                PrReview.findings_posted,
                PrReview.created,
                RdPr.additions + RdPr.deletions,
                RdReviewRun.features_json,
            )
            .join(RdPr, (RdPr.repo == PrReview.repo) & (RdPr.number == PrReview.number))
            .outerjoin(RdReviewRun, RdReviewRun.pr_review_id == PrReview.id)
            .where(
                PrReview.pipeline_run_id.in_(reviews[start : start + CHUNK]),
                PrReview.status == "done",
                PrReview.detail.in_(PUBLISHED),
                RdPr.truncated.is_(False),
                RdPr.state == "MERGED",
                RdPr.collected >= PrReview.updated,  # collected since the review was posted
            )
        ).all()
        posted = [row[1] for row in known if row[1] is not None]
        items: dict[int, list[tuple[str, str, str, str]]] = {}
        for review_id, cls, severity, valid, acted in s.execute(
            select(RdItem.github_review_id, RdItem.cls, RdItem.severity, RdItem.valid, RdItem.acted).where(
                RdItem.github_review_id.in_(posted), RdItem.reviewer == REVIEWER, RdItem.kind == "inline"
            )
        ).all():
            items.setdefault(cast(int, review_id), []).append((cls, severity, valid, acted))
        for review, review_id, findings_posted, created, changed, features in known:
            left = items.get(review_id, []) if review_id is not None else []
            if len(left) < findings_posted:
                continue  # it posted findings the store does not hold as inline comments
            if any(
                cls in UNJUDGED or (cls == "finding" and acted not in (*ACTED, "none")) for cls, _, _, acted in left
            ):
                continue  # not judged, or its fate not read yet
            score = sum(
                SEVERITY.get(severity, 1.0)
                for cls, severity, valid, acted in left
                if cls == "finding" and acted in ACTED and valid != "no"
            )
            # The size it was reviewed at where that was recorded, else the pull request's at the merge.
            lines = cast(dict[str, Any], json.loads(features or "{}")).get("lines", changed)
            if created.tzinfo is None:  # SQLite keeps no zone
                created = created.replace(tzinfo=datetime.UTC)
            out[cast(int, review)] = Outcome(score, bisect.bisect_right(SIZE_BANDS, lines), created)
    return out


def _calls(s: Session, run_ids: list[int]) -> dict[int, list[tuple[Arm | None, dict[str, Any]]]]:
    """Each run's model calls in order: the arm that answered (None where the call does not say) and what it recorded."""
    out: dict[int, list[tuple[Arm | None, dict[str, Any]]]] = {}
    for start in range(0, len(run_ids), CHUNK):
        events = s.execute(
            select(RunEvent.run_id, RunEvent.payload_json)
            .where(RunEvent.run_id.in_(run_ids[start : start + CHUNK]), RunEvent.kind == "llm_response")
            .order_by(RunEvent.id)
        ).all()
        for run_id, payload in events:
            got = cast(dict[str, Any], json.loads(payload))
            named = got.get("resolved_model") and got.get("reasoning_effort")
            arm = (str(got["resolved_model"]), str(got["reasoning_effort"])) if named else None
            out.setdefault(run_id, []).append((arm, got))
    return out


def table(
    members: Sequence[tuple[str, str | None]], efforts: Sequence[str], seen: Mapping[Arm, Seen]
) -> list[tuple[str, str, int, float, float, float, float]]:
    """(model, effort, reviews seen, score a review, score per effective dollar, the same adjusted for size and date, chance) of each arm of a group whose plans have as much left as each other: the
    member is drawn by the mean weight of its efforts, then the effort by its weight. `members` are (model, its own effort or None)."""
    by_member = [[(m, e) for e in ([own] if own else list(efforts))] for m, own in members]
    drawn = [weights(arms, seen) for arms in by_member]
    total = sum(sum(w) / len(w) for w in drawn)
    return [
        (model, effort, got.runs, got.per_review, got.per_usd, got.adjusted, sum(w) / len(w) / total * weight / sum(w))
        for arms, w in zip(by_member, drawn, strict=True)
        for (model, effort), weight in zip(arms, w, strict=True)
        for got in [seen.get((model, effort), Seen())]
    ]


class Odds:
    """`weights` over the database's history, read at most every `TTL_S`. A history that cannot be read makes the draw equal, not the review fail."""

    def __init__(self, sessions: Callable[[], AbstractContextManager[Session]], cost: Cost) -> None:
        self.sessions = sessions
        self.cost = cost
        self._lock = threading.Lock()
        self._seen: dict[Arm, Seen] = {}
        self._at: float | None = None

    def __call__(self, arms: Sequence[Arm]) -> list[float]:
        with self._lock:
            if self._at is None or time.monotonic() - self._at > TTL_S:
                try:
                    with self.sessions() as s:
                        self._seen = history(s, self.cost)
                except Exception:
                    log.warning("could not read what earlier reviews found: the draw is equal", exc_info=True)
                    self._seen = {}
                self._at = time.monotonic()
            return weights(arms, self._seen)
