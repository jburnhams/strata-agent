"""Which models should author, judge and score: found by simulated annealing, not by running every combination.

Jonathan, 2026-12-16: random combinations, drop the losers quickly and converge on the winner, instead of an exhaustive grid. The walk is
the shared one (`strata_python.search.anneal`); this module is what is specific to diagrams: the space (an author, a judge, a scorer; the
judge is never the author) and how a combination is evaluated on briefs.

What a combination scores is the mean *reference* fidelity of its approved drawings: one fixed, different vision model scores every
combination's drawings against the brief's own checks. Each combination's own scorer would not do: a lenient scorer would win by
being lenient. A drawing with no approval, or a run that failed for the combination's own reasons, scores 0. A run lost to
infrastructure (the model service down, a rate limit) is not the combination's fault: it is left out (and asked again), and a
combination left with no scored run is not ranked. The scorer's own quality is a different question: its agreement with the reference
is reported (`Record.gap()`). Cost per run is the list price of the author, judge, scorer and sub-agents (lost runs included), and the
reference's calls are counted apart, as the price of measuring."""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from strata_python import search

from strataagent import clients

if TYPE_CHECKING:
    from strataagent import llm
    from strataagent.diagrams.brief import DiagramBrief

Point = search.Point  # (author, judge, scorer)


def space(authors: Sequence[str], judges: Sequence[str], scorers: Sequence[str]) -> search.Space:
    """The models to choose from; a judge that is the author is not a combination (strata-agent refuses it)."""
    return search.Space(
        {"author": tuple(authors), "judge": tuple(judges), "scorer": tuple(scorers)},
        valid=lambda p: p["author"] != p["judge"],
    )


def label(p: Point) -> str:
    """`author+judge+scorer`: the tag a combination's runs carry."""
    return "+".join(str(x) for x in p)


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
) -> search.Evaluate:
    """The `evaluate` of `anneal` on the real system: runs the briefs through `arm` with the combination's author, judge and scorer
    (tagged `<experiment>/<combination>`, so the runs are in the database like any others), then has the `reference` model score each
    approved drawing. A run lost to infrastructure has no fidelity (None), and so has a drawing the reference could not score."""
    from strataagent import db, llm, settings
    from strataagent.diagrams import arms, fidelity, harness

    by_title = {b.title: b for b in briefs}

    def run(combo: Point, titles: list[Hashable]) -> search.Result:
        author, judge, scorer = (str(x) for x in combo)
        with db.session() as s, db.sessions() as session_factory:
            rows = arms.compare(
                s,
                [by_title[str(t)] for t in titles],
                arms=[arm],
                runs=1,
                model=author,
                judge_model=judge,
                allow_paid=allow_paid,
                max_turns=max_turns,
                max_cost_usd=max_cost_usd,
                score=True,
                score_model=scorer,
                workers=workers,
                session_factory=session_factory,
                llm_client=llm_client,
                root=root,
                experiment=f"{experiment}/{label(combo)}",
            )
            ask = llm_client or clients.make_client(base_url=settings.models_url())
            values: dict[Hashable, float | None] = {}
            own: dict[Hashable, float | None] = {}
            cost = overhead = 0.0
            for row in rows:
                # what a run cost counts whether or not it was lost: a rate-limited run that burnt tokens first is still money spent
                cost += row.list_cost_usd or (arms.tree_cost(s, row.run_id).list_usd if row.run_id is not None else 0.0)
                own[row.brief] = row.fidelity
                if row.infra or (row.run_id is None and not row.error):
                    values[row.brief] = None
                    continue
                if row.run_id is None:  # the combination could not start a run: that counts against it
                    values[row.brief] = 0.0
                    continue
                try:
                    sha = harness.finalize(s, row.run_id, root=root).render_sha256
                    if sha is None:  # nothing approved to draw
                        values[row.brief] = 0.0
                    elif scorer == reference and row.fidelity is not None:
                        values[row.brief] = row.fidelity
                    else:
                        got = fidelity.score_run(
                            s, row.run_id, by_title[row.brief], sha, model=reference, client=ask, root=root
                        )
                        overhead += got.cost_usd
                        values[row.brief] = got.score
                except (RuntimeError, ValueError, KeyError, llm.LlmError):
                    values[row.brief] = None
            s.commit()
            return search.Result(values, own, cost=cost, overhead=overhead)

    return run
