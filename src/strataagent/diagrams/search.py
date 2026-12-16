"""Which models should author, judge and score: found by simulated annealing, not by running every combination.

Jonathan, 2026-12-16: random combinations, drop the losers quickly and converge on the winner, instead of an exhaustive grid.

A *combination* is an author model, a judge model and a scorer model. The space is their product (minus the combinations where
the judge is the author, which strata-agent refuses). A step evaluates one combination on a few briefs, and the next step is a
neighbour of the current one (one of the three changed), taken if it scores better, or, with a probability that falls as the
search cools, even if it scores worse. So the search wanders at first and settles on the best region later.

What a combination scores is the mean *reference* fidelity of its approved drawings: one fixed, different vision model scores every
combination's drawings against the brief's own checks. Each combination's own scorer would not do: a lenient scorer would win by
being lenient. A drawing with no approval, or a run that failed for the combination's own reasons, scores 0. A run lost to
infrastructure (the model service down, a rate limit) is not the combination's fault: it is left out, and a combination left with
no scored run is not ranked. The scorer's own quality is a different question: its agreement with the reference is reported.

A combination seen again is given more briefs (never the same one twice), so its mean firms up as the search returns to it. A new
combination first gets a small probe; only one within `margin` of the best so far is topped up, so a clear loser costs a few runs."""

from __future__ import annotations

import dataclasses
import math
import random
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from strataagent import llm
    from strataagent.diagrams.brief import DiagramBrief


@dataclasses.dataclass(frozen=True)
class Combo:
    author: str
    judge: str
    scorer: str

    @property
    def label(self) -> str:
        return f"{self.author}+{self.judge}+{self.scorer}"


@dataclasses.dataclass(frozen=True)
class Space:
    authors: tuple[str, ...]
    judges: tuple[str, ...]
    scorers: tuple[str, ...]

    def valid(self, c: Combo) -> bool:
        return c.author != c.judge  # the author must not mark its own work

    def combos(self) -> list[Combo]:
        return [c for a in self.authors for j in self.judges for s in self.scorers if self.valid(c := Combo(a, j, s))]

    def start(self, rng: random.Random) -> Combo:
        return rng.choice(self.combos())

    def neighbour(self, c: Combo, rng: random.Random) -> Combo:
        """One factor changed to another value; the combination itself when there is nowhere to go."""
        moves = [
            d
            for field, values in (("author", self.authors), ("judge", self.judges), ("scorer", self.scorers))
            for v in values
            if v != getattr(c, field) and self.valid(d := dataclasses.replace(c, **{field: v}))
        ]
        return rng.choice(moves) if moves else c


@dataclasses.dataclass
class Result:
    """What evaluating a combination on some briefs gave: per brief the reference fidelity (None when lost to infrastructure), the
    combination's own scorer's fidelity for the same drawing, and what it cost at list price."""

    fidelity: dict[str, float | None]
    own: dict[str, float | None] = dataclasses.field(default_factory=lambda: {})
    cost: float = (
        0.0  # the combination's own runs (author, judge, scorer, sub-agents) at list price: what using it costs
    )
    ref_cost: float = 0.0  # the reference scorer's calls: the price of measuring, not of the combination


@dataclasses.dataclass
class Record:
    """Everything known about one combination."""

    combo: Combo
    fidelity: dict[str, float] = dataclasses.field(default_factory=lambda: {})
    own: dict[str, float] = dataclasses.field(default_factory=lambda: {})
    cost: float = 0.0
    ref_cost: float = 0.0
    runs: int = 0  # runs the cost covers (lost runs cost money too, so they count here but not in n)

    @property
    def cost_per_run(self) -> float | None:
        return self.cost / self.runs if self.runs else None

    def value(self, cost_weight: float = 0.0) -> float | None:
        """What the search maximises: the mean reference fidelity less `cost_weight` times the list cost of a run (USD)."""
        if self.mean is None:
            return None
        return self.mean - cost_weight * (self.cost_per_run or 0.0)

    @property
    def n(self) -> int:
        return len(self.fidelity)

    @property
    def mean(self) -> float | None:
        return sum(self.fidelity.values()) / self.n if self.n else None

    def agreement(self) -> float | None:
        """Mean absolute gap between the combination's own scorer and the reference on the drawings both scored (lower is closer)."""
        both = [abs(self.own[t] - v) for t, v in self.fidelity.items() if self.own.get(t) is not None]
        return sum(both) / len(both) if both else None

    def add(self, r: Result) -> None:
        for title, v in r.fidelity.items():
            if v is not None:
                self.fidelity[title] = v
        self.own.update({t: v for t, v in r.own.items() if v is not None})
        self.cost += r.cost
        self.ref_cost += r.ref_cost
        self.runs += len(r.fidelity)


@dataclasses.dataclass
class Step:
    index: int
    combo: Combo
    briefs: list[str]
    mean: float | None
    accepted: bool
    temperature: float
    best: Combo | None


Evaluate = Callable[[Combo, list[str]], Result]


def anneal(
    space: Space,
    briefs: Sequence[str],
    evaluate: Evaluate,
    *,
    steps: int = 12,
    probe: int = 4,
    top_up: int = 8,
    margin: float = 0.10,
    cost_weight: float = 0.0,
    t0: float = 0.10,
    cooling: float = 0.85,
    seed: int = 0,
    max_cost: float | None = None,
    log: Callable[[str], None] = lambda _m: None,
) -> tuple[dict[Combo, Record], list[Step]]:
    """Simulated annealing over `space`, scoring a combination on briefs by `evaluate(combo, brief titles)`. Returns every combination
    tried with what is known of it, and the steps taken, in order. Stops after `steps` steps, or when the spend (the sum of
    `Result.cost`) passes `max_cost`. The same seed gives the same walk when `evaluate` is deterministic."""
    if not space.combos():
        raise ValueError("The space has no valid combination: the judge must differ from the author.")
    rng = random.Random(seed)  # noqa: S311  (a reproducible walk, not security)
    order = list(briefs)
    rng.shuffle(
        order
    )  # every combination draws from the same shuffled list, so two of them are compared on the same early briefs
    records: dict[Combo, Record] = {}
    trail: list[Step] = []
    current = space.start(rng)
    current_mean: float | None = None
    spend = 0.0

    def ensure(c: Combo, want: int) -> None:
        nonlocal spend
        rec = records.setdefault(c, Record(c))
        # a brief this combination lost to infrastructure is asked again, so it is "seen" only once it has a score
        todo = [t for t in order if t not in rec.fidelity][: max(0, want - rec.n)]
        if todo:
            r = evaluate(c, todo)
            rec.add(r)
            spend += r.cost + r.ref_cost

    def best_mean() -> float | None:
        ms = [v for r in records.values() if (v := r.value(cost_weight)) is not None]
        return max(ms) if ms else None

    for i in range(steps):
        if max_cost is not None and spend >= max_cost:
            log(f"stopping: spent ${spend:.3f} of ${max_cost:.3f}")
            break
        temp = t0 * cooling**i
        cand = current if i == 0 else space.neighbour(current, rng)
        have = cand in records
        ensure(cand, probe)
        rec = records[cand]
        lead = best_mean()
        # a combination clearly behind the best so far is dropped after its probe, and stays dropped when the walk comes back to it; one still
        # in the running gets more briefs each visit (it firms up the estimate the search stands on)
        if (v := rec.value(cost_weight)) is not None and (lead is None or v >= lead - margin):
            ensure(cand, rec.n + top_up if have else probe + top_up)
        m = rec.value(cost_weight)
        if i == 0:
            accepted = True
        elif m is None:
            accepted = False  # nothing scored (lost to infrastructure): stay where we are
        elif current_mean is None or m >= current_mean:
            accepted = True
        else:
            accepted = rng.random() < math.exp((m - current_mean) / temp)
        if accepted:
            current, current_mean = cand, m
        best = max(
            (r for r in records.values() if r.mean is not None), key=lambda r: r.value(cost_weight) or 0.0, default=None
        )
        trail.append(Step(i, cand, order[: rec.n], m, accepted, temp, best.combo if best else None))
        log(
            f"step {i + 1}/{steps}: {cand.label} "
            + (f"mean {m:.3f} on {rec.n}" if m is not None else "nothing scored")
            + (" accepted" if accepted else " rejected")
            + f" (T {temp:.3f}, spent ${spend:.3f})"
        )
    return records, trail


def ranking(records: dict[Combo, Record], *, min_n: int = 1, cost_weight: float = 0.0) -> list[Record]:
    """The combinations with at least `min_n` scored briefs, best value first (more briefs first on a tie)."""
    return sorted(
        (r for r in records.values() if r.n >= min_n and r.mean is not None),
        key=lambda r: (-(r.value(cost_weight) or 0.0), -r.n),
    )


def evaluator(
    briefs: Sequence[DiagramBrief],
    *,
    reference: str,
    experiment: str,
    allow_paid: bool = False,
    workers: int = 1,
    max_turns: int = 30,
    max_cost_usd: float = 1.0,
    arm: str = "svg:monty_xml",
    llm_client: llm.LlmClient | None = None,
    root: Path | None = None,
) -> Evaluate:
    """The `evaluate` of `anneal` on the real system: runs the briefs through `arm` with the combination's author, judge and scorer
    (tagged `<experiment>/<combination>`, so the runs are in the database like any others), then has the `reference` model score each
    approved drawing. A run lost to infrastructure has no fidelity (None), and so has a drawing the reference could not score."""
    from strataagent import db, llm, settings
    from strataagent.diagrams import arms, fidelity, harness

    by_title = {b.title: b for b in briefs}

    def run(combo: Combo, titles: list[str]) -> Result:
        with db.session() as s, db.sessions() as session_factory:
            rows = arms.compare(
                s,
                [by_title[t] for t in titles],
                arms=[arm],
                runs=1,
                model=combo.author,
                judge_model=combo.judge,
                allow_paid=allow_paid,
                max_turns=max_turns,
                max_cost_usd=max_cost_usd,
                score=True,
                score_model=combo.scorer,
                workers=workers,
                session_factory=session_factory,
                llm_client=llm_client,
                root=root,
                experiment=f"{experiment}/{combo.label}",
            )
            ask = llm_client or llm.StrataModelsClient(base_url=settings.models_url())
            out = Result(fidelity={})
            for row in rows:
                out.cost += row.list_cost_usd
                out.own[row.brief] = row.fidelity
                if row.infra or (row.run_id is None and not row.error):
                    out.fidelity[row.brief] = None
                    continue
                if row.run_id is None:  # the combination could not start a run: that counts against it
                    out.fidelity[row.brief] = 0.0
                    continue
                try:
                    sha = harness.finalize(s, row.run_id, root=root).render_sha256
                    if sha is None:  # nothing approved to draw
                        out.fidelity[row.brief] = 0.0
                        continue
                    if combo.scorer == reference and row.fidelity is not None:
                        out.fidelity[row.brief] = row.fidelity
                        continue
                    got = fidelity.score_run(
                        s, row.run_id, by_title[row.brief], sha, model=reference, client=ask, root=root
                    )
                    out.ref_cost += got.cost_usd
                    out.fidelity[row.brief] = got.score
                except (RuntimeError, ValueError, KeyError, llm.LlmError):
                    out.fidelity[row.brief] = None
            s.commit()
            return out

    return run
