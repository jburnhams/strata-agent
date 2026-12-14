"""Which way of drawing wins: the same briefs through the shape arm and the SVG arm, side by side.

Not decided by argument (Jonathan, 2026-12-14): a model that writes SVG directly may beat tools that abstract over it,
or not. This runs each brief through each arm `runs` times and reports, per arm, the share of runs that **met the brief**
(the run ended `done` and the code checks find nothing wrong on the approved drawing) with what each cost. It is the
seed of the strata-models `diagram` role evals (docs/diagrams.md): the primary metric is the same, the pairing is by
brief, and cost and turns are guards, never the score. The judge's own agreement with a person's look is a separate
check this does not make."""

import statistics
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import Field
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent import llm
from strataagent.diagrams import harness, profiles
from strataagent.diagrams.brief import DiagramBrief

# An arm is "shapes", "svg" (the full toolset), or "svg:<profile>" for one step of the ladder (`profiles.py`).
Arm = str


def parse_arm(arm: str) -> tuple[Literal["shapes", "svg"], str | None]:
    """The harness arm and the profile an arm label names. Raises ValueError for one that does not exist."""
    if arm == "shapes":
        return "shapes", None
    if arm == "svg":
        return "svg", None
    if arm.startswith("svg:"):
        profiles.get(arm.removeprefix("svg:"))
        return "svg", arm.removeprefix("svg:")
    raise ValueError(f"There is no arm {arm!r}: use shapes, svg, or svg:<profile> ({', '.join(profiles.PROFILES)}).")


LADDER: tuple[Arm, ...] = tuple(f"svg:{n}" for n in profiles.LADDER)


class ArmRow(ApiModel):
    """One run of one arm on one brief."""

    brief: str
    arm: Arm
    repeat: int
    run_id: int | None = None
    status: str = ""
    met: bool = False
    problems: list[str] = Field(default_factory=lambda: [])
    quality: float | None = None  # the universal-checks quality of the approved drawing (svg arms)
    judgements: int = 0
    turns: int = 0
    cost_usd: float = 0.0
    error: str = ""


class ArmSummary(ApiModel):
    arm: Arm
    runs: int
    met: int
    met_share: float
    mean_cost_usd: float
    mean_turns: float
    mean_judgements: float
    mean_quality: float | None = None  # over the runs that have a drawing (svg arms)
    failed_to_run: int


def compare(
    s: Session,
    briefs: Sequence[DiagramBrief],
    *,
    arms: Sequence[Arm] = ("shapes", "svg"),
    runs: int = 1,
    model: str | None = None,
    judge_model: str | None = None,
    allow_paid: bool = False,
    font_files: list[str] | None = None,
    max_turns: int = 30,
    max_cost_usd: float = 1.0,
    llm_client: llm.LlmClient | None = None,
    root: Path | None = None,
    retrospect: bool = False,
) -> list[ArmRow]:
    """Run every brief through every arm `runs` times. Arms alternate within a brief so a service that slows down or
    rate limits does not favour one arm. A run that cannot start or breaks is a row with `error` and `met` False (it
    counts against its arm), never a reason to stop the comparison."""
    rows: list[ArmRow] = []
    for brief in briefs:
        for repeat in range(1, runs + 1):
            for arm in arms:
                row = ArmRow(brief=brief.title, arm=arm, repeat=repeat)
                try:
                    kind, profile = parse_arm(arm)
                    res = harness.run_diagram(
                        s,
                        brief,
                        arm=kind,
                        profile=profile,
                        model=model,
                        judge_model=judge_model,
                        allow_paid=allow_paid,
                        font_files=font_files,
                        max_turns=max_turns,
                        max_cost_usd=max_cost_usd,
                        llm_client=llm_client,
                        root=root,
                        retrospect=retrospect,
                    )
                except (ValueError, RuntimeError, KeyError, llm.LlmError) as e:
                    row.error = str(e)
                else:
                    row.run_id = res.run.id
                    row.status = res.run.status
                    row.problems = res.problems
                    row.quality = res.quality
                    row.judgements = res.judgements
                    row.turns = res.run.turns
                    row.cost_usd = res.run.cost_usd
                    row.met = res.run.status == "done" and res.approved and not res.problems
                rows.append(row)
    return rows


def summarise(rows: Sequence[ArmRow]) -> list[ArmSummary]:
    """Per arm: how many runs met the brief, and the mean cost, turns and judgements (over the runs that ran)."""
    out: list[ArmSummary] = []
    for arm in dict.fromkeys(r.arm for r in rows):
        mine = [r for r in rows if r.arm == arm]
        ran = [r for r in mine if not r.error]
        met = sum(1 for r in mine if r.met)
        out.append(
            ArmSummary(
                arm=arm,
                runs=len(mine),
                met=met,
                met_share=round(met / len(mine), 3) if mine else 0.0,
                mean_cost_usd=round(statistics.fmean(r.cost_usd for r in ran), 4) if ran else 0.0,
                mean_turns=round(statistics.fmean(r.turns for r in ran), 1) if ran else 0.0,
                mean_judgements=round(statistics.fmean(r.judgements for r in ran), 1) if ran else 0.0,
                mean_quality=round(statistics.fmean(r.quality for r in ran if r.quality is not None), 3)
                if any(r.quality is not None for r in ran)
                else None,
                failed_to_run=len(mine) - len(ran),
            )
        )
    return out
