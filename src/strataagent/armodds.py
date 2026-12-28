"""How likely a review is to be given each model and thinking effort, from what earlier reviews found with them.

An arm is a model and the effort it was set to. Its worth is the mean number of findings (at most `CAP` a review) of the first reviews it answered in the
last `WINDOW_DAYS`, divided by what the effort costs (`EFFORT_COST`), so a higher effort has to find enough more to be drawn more often. An arm's weight is
drawn towards the average of the arms with data while it has few reviews (`PRIOR_RUNS`), an arm with none has exactly the average, and with no data at all
every arm is equal. No arm falls below `FLOOR` of the average, so each keeps being tried and can recover. Follow-up reviews and the other stages of a
pipeline are not counted: they are asked a narrower question."""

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

from strataagent.models import AgentRun, RunEvent

log = logging.getLogger(__name__)

TEMPLATE_NAME = "github.pr-review"
EFFORT_COST = {"low": 1.0, "medium": 1.25, "high": 1.6}
CAP = 3
PRIOR_RUNS = 20
FLOOR = 0.1
WINDOW_DAYS = 14
TTL_S = 900.0
CHUNK = 500

Arm = tuple[str, str]  # model, effort


@dataclass(frozen=True)
class Seen:
    runs: int = 0
    findings: int = 0  # capped per review

    @property
    def mean(self) -> float:
        return self.findings / self.runs if self.runs else 0.0


def agent_efforts(choices: Iterable[str]) -> list[str]:
    """Effort settings as the agents are set: `none` and the model's own (empty) are their least, `low`; each once, in order."""
    return list(dict.fromkeys("low" if c in ("", "none") else c for c in choices))


def cost(effort: str) -> float:
    return EFFORT_COST.get(effort, 1.0)


def weights(arms: Sequence[Arm], seen: Mapping[Arm, Seen]) -> list[float]:
    """The weight of each of `arms`. The average they are drawn towards is over every arm seen, not only these, so a choice between one
    known arm and one unknown still compares the known one with the rest."""
    values = {a: s.mean / cost(a[1]) for a, s in seen.items() if s.runs}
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
    """What the first reviews of the last `days` found, by the model and effort that gave each its last answer."""
    since = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=days)
    rows = s.execute(
        select(AgentRun.id, AgentRun.spec_json, AgentRun.outcome_json).where(
            AgentRun.template_name == TEMPLATE_NAME, AgentRun.status == "done", AgentRun.created >= since
        )
    ).all()
    found: dict[int, int] = {}
    for run_id, spec, outcome in rows:
        context = cast(dict[str, Any], json.loads(spec).get("context") or {})
        out = cast(dict[str, Any], json.loads(outcome or "{}"))
        if context.get("stage") == "review" and not context.get("followup") and out.get("status") == "done":
            found[run_id] = min(len(cast(list[Any], out.get("findings") or [])), CAP)
    tally: dict[Arm, tuple[int, int]] = {}
    for arm, run_id in _answered(s, list(found)):
        runs, total = tally.get(arm, (0, 0))
        tally[arm] = (runs + 1, total + found[run_id])
    return {arm: Seen(runs, total) for arm, (runs, total) in tally.items()}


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
) -> list[tuple[str, str, int, float, float]]:
    """(model, effort, reviews seen, findings a review, chance) of each arm of a group whose plans have as much left as each other: the
    member is drawn by the mean weight of its efforts, then the effort by its weight. `members` are (model, its own effort or None)."""
    by_member = [[(m, e) for e in ([own] if own else list(efforts))] for m, own in members]
    drawn = [weights(arms, seen) for arms in by_member]
    total = sum(sum(w) / len(w) for w in drawn)
    return [
        (model, effort, got.runs, got.mean, sum(w) / len(w) / total * weight / sum(w))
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
