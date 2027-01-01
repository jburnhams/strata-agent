"""Rounds a learner was given and found broken, kept as they were to score the reviewer on.

"We need to use the broken versions to improve our judging / review agent so it can find these and similar issues" (the
owner, 2027-01-01). Each had passed a review. A case is a frozen kit (`kit.json`, its pictures and `render-report.json`:
templates and boards are fixed soon after they are reported, and the fault with them) and what must be found in it. A
case with no `must_find` is a control: a good round, where a major finding is a false alarm. Without controls a reviewer
that fails every round would score full marks.

A fault is found by a finding that would withdraw the round (major or blocker) in one of the categories it may be filed
under, and, where the category alone would credit a different complaint, with one of its `words`. That is code's reading,
so read the findings of a case that changes before believing it."""

import json
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from pydantic import Field
from strata_python.contracts import ApiModel

from strataagent.roundreview import demand
from strataagent.roundreview.findings import Category, Finding
from strataagent.roundreview.kit import load
from strataagent.roundreview.made import render_findings

LIST = "cases.json"
HOLDS = ("blocker", "major")


class Fault(ApiModel):
    fault: str  # in plain words, for the report
    categories: list[Category] = Field(min_length=1)
    words: list[str] = Field(default_factory=list[str])  # any one of these in the finding; none: the category is enough
    seen_in: str = ""  # how it can be seen (screenshot, kit, play, learner level, other kinds): says what a miss needs


class Case(ApiModel):
    id: str
    kit: str  # the kit's folder, from the list's
    must_find: list[Fault] = Field(default_factory=list[Fault])


class CaseResult(ApiModel):
    name: str
    found: list[str] = Field(default_factory=list[str])
    missed: list[str] = Field(default_factory=list[str])
    false_alarms: list[str] = Field(default_factory=list[str])  # a control's major findings
    by_code: list[str] = Field(default_factory=list[str])  # the found ones no model was needed for
    cost_usd: float = 0.0
    error: str = ""

    @property
    def passed(self) -> bool:
        return not (self.missed or self.false_alarms or self.error)


class Unfinished(RuntimeError):
    """A review that ended with no findings to score, and what it cost all the same."""

    def __init__(self, why: str, cost_usd: float) -> None:
        super().__init__(why)
        self.cost_usd = cost_usd


def read(folder: Path) -> dict[str, Case]:
    """The cases of a folder's `cases.json`, by id. A kit that is not there is an error before any money is spent."""
    try:
        raw: Any = json.loads((folder / LIST).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f'{folder} holds no {LIST}: {{"cases": [{{"id", "kit", "must_find"}}]}}.') from None
    cases = {c.id: c for c in (Case.model_validate(_known(x)) for x in raw["cases"])}
    if gone := [c.kit for c in cases.values() if not (folder / c.kit / "kit.json").is_file()]:
        raise ValueError(f"No kit.json in {', '.join(gone)} under {folder}.")
    return cases


def _known(case: Mapping[str, Any]) -> dict[str, Any]:
    """A case's own fields: a list also keeps what the first review said and how likely the round was to be got right."""
    return {k: v for k, v in case.items() if k in Case.model_fields}


def finds(fault: Fault, finding: Finding) -> bool:
    if finding.severity not in HOLDS or finding.category not in fault.categories:
        return False
    text = f"{finding.title} {finding.body} {finding.evidence}".lower()
    return not fault.words or any(w.lower() in text for w in fault.words)


def score(name: str, case: Case, findings: Iterable[Finding], counted: Iterable[Finding] = ()) -> CaseResult:
    """`findings`: all of the review's. `counted`: those of them code made with no model."""
    every, code = list(findings), list(counted)
    return CaseResult(
        name=name,
        found=[f.fault for f in case.must_find if any(finds(f, x) for x in every)],
        missed=[f.fault for f in case.must_find if not any(finds(f, x) for x in every)],
        by_code=[f.fault for f in case.must_find if any(finds(f, x) for x in code)],
        false_alarms=[] if case.must_find else [f"{x.round}: {x.title}" for x in every if x.severity in HOLDS],
    )


def run(
    folder: Path, review: Callable[[Path], tuple[list[Finding], float]] | None, only: Iterable[str] = ()
) -> list[CaseResult]:
    """Every case scored, or those named in `only`. `review` gives a kit's findings and its cost; None scores what code
    counts alone, which costs nothing. A review that fails is its case's error, and the rest still run."""
    from strataagent.authoring.kinds.round_template import load_render_checks

    cases, wanted = read(folder), set(only)
    if unknown := sorted(wanted - cases.keys()):
        raise ValueError(f"No case named {', '.join(unknown)}. There are: {', '.join(cases)}.")
    out: list[CaseResult] = []
    for name, case in cases.items():
        if wanted and name not in wanted:
            continue
        kit = load(folder / case.kit)
        # The nightly review hands the browser's own findings back beside the reviewer's, so they are scored with it.
        browser = [Finding.model_validate(f) for f in render_findings(load_render_checks(folder / case.kit))]
        counted = [*demand.findings(kit), *browser]
        if review is None:
            out.append(score(name, case, counted, counted))
            continue
        try:
            found, cost = review(folder / case.kit)
        except (KeyError, ValueError, RuntimeError) as e:
            spent = e.cost_usd if isinstance(e, Unfinished) else 0.0
            out.append(CaseResult(name=name, missed=[f.fault for f in case.must_find], error=str(e), cost_usd=spent))
            continue
        out.append(score(name, case, [*found, *browser], counted).model_copy(update={"cost_usd": cost}))
    return out


def told(results: list[CaseResult]) -> str:
    lines: list[str] = []
    for r in results:
        lines.append(
            f"  {'ok  ' if r.passed else 'MISS'} {r.name} ${r.cost_usd:.4f}" + (f" ERROR {r.error}" if r.error else "")
        )
        lines += [f"         found{' (by code)' if w in r.by_code else ''}: {w}" for w in r.found]
        lines += [f"         missed: {w}" for w in r.missed]
        lines += [f"         false alarm: {w}" for w in r.false_alarms]
    found, missed = sum(len(r.found) for r in results), sum(len(r.missed) for r in results)
    controls = sum(1 for r in results if not (r.found or r.missed or r.error))
    alarmed = sum(bool(r.false_alarms) for r in results)
    lines.append(
        f"  faults found {found} of {found + missed}; controls with a false alarm {alarmed} of {controls}; "
        f"${sum(r.cost_usd for r in results):.4f}"
    )
    return "\n".join(lines)
