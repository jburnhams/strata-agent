"""ReviewBench scores kept in the app's records, so runs can be compared over time.

A run folder holds `findings/*.json` (what the reviewer wrote) and `scoring/results.json` with
`results.details.json` (what ReviewBench's judge wrote). Every score is copied as upstream computed it: nothing is
recomputed here. The one thing derived is which known true findings were missed, from upstream's own
`covered_golden_indices` (indices into the golden file's full list), and only when the golden folder is given.

Upstream's headline is the macro average over PRs, so that is what a run's columns hold; the whole `results.json`
(micro averages, severity and category breakdowns, the judge's fingerprint) is kept beside them."""

import datetime
import hashlib
import json
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from strata_python.contracts import ApiModel

from strataagent.models import BenchPr, BenchRun


class BenchScores(ApiModel):
    """ReviewBench's headline numbers; a ratio is null when upstream had nothing to divide by."""

    grounded_precision: float | None
    grounded_recall: float | None
    augmented_precision: float | None
    augmented_recall: float | None
    candidate_count: int
    golden_tp_count: int
    matched_tp_count: int
    novel_tp_count: int


class BenchRunSummary(ApiModel):
    id: int
    name: str
    agent: str
    reviewer_model: str
    judge_model: str
    pr_count: int
    scores: BenchScores
    reviewer_cost_usd: float | None
    judge_cost_usd: float | None
    time_ms: int | None
    note: str
    golden_hash: str
    prs_hash: str
    judged: datetime.datetime


class BenchFinding(ApiModel):
    """One finding the reviewer raised, with the judge's verdict on it."""

    file: str
    start_line: int
    end_line: int
    message: str
    status: Literal["matched_tp", "matched_fp", "novel_tp", "novel_fp"]
    severity: str = ""
    category: str = ""


class BenchGolden(ApiModel):
    """One of the benchmark's known true findings, and whether the reviewer covered it."""

    file: str
    start_line: int
    end_line: int
    message: str
    severity: str
    category: str
    found: bool


class BenchPrResult(ApiModel):
    pr_key: str
    scores: BenchScores
    findings: list[BenchFinding]
    golden: list[BenchGolden] = Field(
        default_factory=lambda: cast("list[BenchGolden]", [])
    )  # empty: imported without --golden


class BenchGroup(ApiModel):
    """The scores for one severity or one category."""

    name: str
    scores: BenchScores


class BenchRunDetail(ApiModel):
    run: BenchRunSummary
    by_severity: list[BenchGroup]
    by_category: list[BenchGroup]
    prs: list[BenchPrResult]


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise ValueError(f"no {path.name} at {path}") from e
    except json.JSONDecodeError as e:
        raise ValueError(f"{path} is not JSON: {e}") from e


def _scores(m: dict[str, Any]) -> BenchScores:
    return BenchScores.model_validate({k: m.get(k) for k in BenchScores.model_fields})


def _total(values: list[float | None]) -> float | None:
    """The sum, or None unless every PR reported it: a partial total would read as a cheap run."""
    known = [v for v in values if v is not None]
    return sum(known) if values and len(known) == len(values) else None


def _findings(details: list[dict[str, Any]]) -> list[BenchFinding]:
    return [
        BenchFinding(
            file=f["file"],
            start_line=f["start_line"],
            end_line=f["end_line"],
            message=f["message"],
            status=f["status"],
            severity=f.get("result_severity") or "",
            category=f.get("result_category") or "",
        )
        for f in details
    ]


def _golden(golden_dir: Path, pr_key: str, details: list[dict[str, Any]]) -> list[BenchGolden]:
    found: set[int] = {i for f in details for i in cast("list[int]", f.get("covered_golden_indices") or [])}
    return [
        BenchGolden(
            file=g["file"],
            start_line=g["start_line"],
            end_line=g["end_line"],
            message=g["message"],
            severity=g.get("severity") or "",
            category=g.get("category") or "",
            found=i in found,
        )
        for i, g in enumerate(_read(golden_dir / f"{pr_key}.json")["findings"])
        if g.get("tp_fp") == "tp"
    ]


def _check_golden(golden_dir: Path, pr_keys: list[str], expected: str) -> None:
    """The golden folder must be the one the run was judged against: the covered indices point into its files.

    Upstream hashes the raw text of each scored PR's golden file, in key order, joined by a newline
    (`computeEvalConfig` in scripts/eval/eval.ts, pinned 83b03d3). A run judged with producer exclusions hashes
    the filtered set instead, which this does not reproduce, so such a run cannot be imported with `--golden`.
    """
    text = "\n".join(
        (golden_dir / f"{k}.json").read_text(encoding="utf-8") for k in pr_keys if (golden_dir / f"{k}.json").exists()
    )
    if hashlib.sha256(text.encode()).hexdigest() != expected:
        raise ValueError(f"{golden_dir} is not the golden set this run was judged against (golden_hash differs)")


def import_run(
    s: Session,
    run_dir: Path,
    *,
    name: str | None = None,
    golden_dir: Path | None = None,
    reviewer_model: str | None = None,
    reviewer_cost_usd: float | None = None,
    judge_cost_usd: float | None = None,
    note: str = "",
) -> BenchRunSummary:
    """Store one judged run folder under `name` (default the folder's), replacing an earlier import of that name."""
    results_path = run_dir / "scoring" / "results.json"
    results = _read(results_path)
    details = {d["pr_key"]: d["candidate_findings"] for d in _read(run_dir / "scoring" / "results.details.json")}
    scored = {p["pr_key"]: p["metrics"]["overall"] for p in results["per_pr"]}
    # Only the PRs the judge scored: a findings folder can hold more (`--limit`), and their cost is not this score's.
    files: dict[str, dict[str, Any]] = {
        p.stem: _read(p) for p in sorted((run_dir / "findings").glob("*.json")) if p.stem in scored
    }
    # One entry per scored PR, an empty one where its findings file is missing, so a partial total is never shown.
    usage: list[dict[str, Any]] = [(files[k].get("usage") or {}) if k in files else {} for k in scored]
    time_ms = _total([u.get("time_in_ms") for u in usage])
    config = results["eval_config"]
    # A scored PR with no details entry would be stored as "raised nothing"; an entry with no candidates is fine.
    if missing := sorted(set(scored) - set(details)):
        raise ValueError(f"results.details.json has no entry for {', '.join(missing)}")
    if golden_dir is not None:
        _check_golden(golden_dir, sorted(scored), str(config["golden_hash"]))
    overall = _scores(results["macro"]["overall"])
    # Macro counts are averages over PRs; the run's counts are totals, which the micro average holds.
    counts = _scores(results["micro"]["overall"])

    name = name or run_dir.resolve().name
    old = s.scalar(select(BenchRun.id).where(BenchRun.name == name))
    if old is not None:
        s.execute(delete(BenchPr).where(BenchPr.run_id == old))
        s.execute(delete(BenchRun).where(BenchRun.id == old))
    run = BenchRun(
        name=name,
        agent=", ".join(sorted({str(f.get("agent") or "") for f in files.values()} - {""})),
        reviewer_model=reviewer_model or ", ".join(sorted({str(f.get("model") or "") for f in files.values()} - {""})),
        judge_model=str(config["classifier_model"]),
        pr_count=int(results["pr_count"]),
        grounded_precision=overall.grounded_precision,
        grounded_recall=overall.grounded_recall,
        augmented_precision=overall.augmented_precision,
        augmented_recall=overall.augmented_recall,
        candidate_count=counts.candidate_count,
        golden_tp_count=counts.golden_tp_count,
        matched_tp_count=counts.matched_tp_count,
        novel_tp_count=counts.novel_tp_count,
        reviewer_cost_usd=reviewer_cost_usd
        if reviewer_cost_usd is not None
        else _total([u.get("cost_usd") for u in usage]),
        judge_cost_usd=judge_cost_usd,
        time_ms=None if time_ms is None else int(time_ms),
        note=note,
        golden_hash=str(config["golden_hash"]),
        prs_hash=str(config["evaluated_prs_hash"]),
        results_json=json.dumps(results),  # unsorted: upstream lists severities high to low
        judged=datetime.datetime.fromtimestamp(results_path.stat().st_mtime, datetime.UTC),
    )
    s.add(run)
    s.flush()
    for pr_key, metrics in scored.items():
        found = details[pr_key]
        s.add(
            BenchPr(
                run_id=run.id,
                pr_key=pr_key,
                scores_json=_scores(metrics).model_dump_json(),
                findings_json=json.dumps([f.model_dump() for f in _findings(found)]),
                golden_json=json.dumps(
                    [g.model_dump() for g in _golden(golden_dir, pr_key, found)] if golden_dir else []
                ),
            )
        )
    s.commit()
    return _summary(run)


def _summary(run: BenchRun) -> BenchRunSummary:
    judged = run.judged
    return BenchRunSummary(
        id=run.id,
        name=run.name,
        agent=run.agent,
        reviewer_model=run.reviewer_model,
        judge_model=run.judge_model,
        pr_count=run.pr_count,
        scores=BenchScores.model_validate({k: getattr(run, k) for k in BenchScores.model_fields}),
        reviewer_cost_usd=run.reviewer_cost_usd,
        judge_cost_usd=run.judge_cost_usd,
        time_ms=run.time_ms,
        note=run.note,
        golden_hash=run.golden_hash,
        prs_hash=run.prs_hash,
        judged=judged.replace(tzinfo=datetime.UTC) if judged.tzinfo is None else judged,  # SQLite drops the zone
    )


def list_runs(s: Session) -> list[BenchRunSummary]:
    """Every imported run, the latest judged first."""
    return [_summary(r) for r in s.scalars(select(BenchRun).order_by(BenchRun.judged.desc(), BenchRun.id.desc()))]


def get_run(s: Session, run_id: int) -> BenchRunDetail:
    run = s.get(BenchRun, run_id)
    if run is None:
        raise KeyError(f"no benchmark run {run_id}")
    macro = json.loads(run.results_json)["macro"]
    prs = s.scalars(select(BenchPr).where(BenchPr.run_id == run_id).order_by(BenchPr.pr_key))
    return BenchRunDetail(
        run=_summary(run),
        by_severity=[BenchGroup(name=k, scores=_scores(v)) for k, v in macro.get("by_severity", {}).items()],
        by_category=[BenchGroup(name=k, scores=_scores(v)) for k, v in macro.get("by_category", {}).items()],
        prs=[
            BenchPrResult(
                pr_key=p.pr_key,
                scores=BenchScores.model_validate_json(p.scores_json),
                findings=[BenchFinding.model_validate(f) for f in json.loads(p.findings_json)],
                golden=[BenchGolden.model_validate(g) for g in json.loads(p.golden_json)],
            )
            for p in prs
        ],
    )
