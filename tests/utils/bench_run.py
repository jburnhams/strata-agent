"""A judged ReviewBench run folder in miniature, in the shape upstream's judge writes (all names made up)."""

import hashlib
import json
from pathlib import Path
from typing import Any

PR_KEY = "example_shop_7-abcdef01"


def _scores(**over: Any) -> dict[str, Any]:
    return {
        "grounded_precision": 1.0,
        "grounded_recall": 0.5,
        "augmented_precision": 0.5,
        "augmented_recall": 0.5,
        "candidate_count": 2,
        "golden_tp_count": 2,
        "matched_tp_count": 1,
        "novel_tp_count": 0,
        **over,
    }


def make_run(root: Path, name: str = "run-a", *, cost: float | None = 0.25) -> tuple[Path, Path]:
    """Write the run folder and the golden folder; returns both."""
    run, golden = root / name, root / "golden"
    for folder in (run / "findings", run / "scoring", golden):
        folder.mkdir(parents=True, exist_ok=True)
    usage: dict[str, Any] = {"time_in_ms": 1500, **({} if cost is None else {"cost_usd": cost})}
    findings = {"agent": "strata-agent", "model": "test-model", "findings": [], "usage": usage}
    (run / "findings" / f"{PR_KEY}.json").write_text(json.dumps(findings))
    # Not scored (`--limit`): its cost must not be counted.
    (run / "findings" / "example_shop_8-00000000.json").write_text(json.dumps({"usage": {"cost_usd": 9}}))
    place = {"file": "src/cart.py", "start_line": 3, "end_line": 4}
    known = [("fp", "Not a bug."), ("tp", "Total ignores quantity."), ("tp", "Empty cart divides by zero.")]
    (golden / f"{PR_KEY}.json").write_text(
        json.dumps({"findings": [{**place, "tp_fp": t, "message": m, "severity": "high"} for t, m in known]})
    )
    block = {"overall": _scores(), "by_severity": {"high": _scores(grounded_precision=None)}, "by_category": {}}
    results = {
        "macro": block,
        "micro": block,
        "pr_count": 1,
        "per_pr": [{"pr_key": PR_KEY, "metrics": {"overall": _scores()}}],
        "eval_config": {
            "classifier_model": "strata/judge",
            "golden_hash": hashlib.sha256((golden / f"{PR_KEY}.json").read_text().encode()).hexdigest(),
            "evaluated_prs_hash": "p" * 64,
        },
    }
    (run / "scoring" / "results.json").write_text(json.dumps(results))
    details = [
        {**place, "message": "Total ignores quantity.", "status": "matched_tp", "covered_golden_indices": [1]},
        {**place, "message": "Rename this.", "status": "novel_fp", "result_severity": "low"},
    ]
    (run / "scoring" / "results.details.json").write_text(
        json.dumps([{"pr_key": PR_KEY, "candidate_findings": details}])
    )
    return run, golden
