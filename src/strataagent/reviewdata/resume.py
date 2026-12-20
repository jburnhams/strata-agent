"""Resuming failed reviews under different compaction settings, to see whether compaction prevents the failure.

A failed review's rows (its pipeline run, agent runs, ledger, artifacts and the review row) are exported from the live database to a file, imported into
a replay's scratch database, and the review is carried on there the way the poller does (`pipelines.reopen_failed`) with the arm's compaction on the
carried-on run. Nothing touches the live database or GitHub."""

import base64
import json
import os
from pathlib import Path
from typing import Any, cast

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from strataagent import settings
from strataagent.models import AgentRun, Artifact, PipelineRun, PrReview, RunEvent

_TABLES: tuple[type, ...] = (PipelineRun, AgentRun, RunEvent, Artifact, PrReview)


def _row(obj: Any) -> dict[str, Any]:
    return {c.key: getattr(obj, c.key) for c in obj.__mapper__.column_attrs}


def failed_runs(s: Session, *, since_days: int = 10) -> list[AgentRun]:
    """Agent runs of a review that failed on an empty response (the output cap, or a stop with nothing said): what compaction might have prevented."""
    from datetime import UTC, datetime, timedelta

    cutoff = datetime.now(UTC) - timedelta(days=since_days)
    runs = s.scalars(
        select(AgentRun)
        .where(AgentRun.status == "failed", AgentRun.created > cutoff, AgentRun.template_name == "github.pr-review")
        .order_by(AgentRun.id)
    ).all()
    return [r for r in runs if "empty response" in (r.outcome_json or "")]


def export_run(s: Session, run_id: int) -> dict[str, Any]:
    """The rows one failed review needs, as JSON-able dicts (artifact bytes included)."""
    run = s.get_one(AgentRun, run_id)
    pid = run.pipeline_run_id
    if pid is None:
        raise ValueError(f"run {run_id} belongs to no pipeline")
    runs = list(s.scalars(select(AgentRun).where(AgentRun.pipeline_run_id == pid)))
    ids = [r.id for r in runs]
    review = s.scalars(select(PrReview).where(PrReview.pipeline_run_id == pid)).first()
    if review is None:
        raise ValueError(f"pipeline {pid} has no review row")
    rows: dict[str, list[dict[str, Any]]] = {
        "pipeline_runs": [_row(s.get_one(PipelineRun, pid))],
        "runs": [_row(r) for r in runs],
        "run_events": [_row(e) for e in s.scalars(select(RunEvent).where(RunEvent.run_id.in_(ids)))],
        "artifacts": [_row(a) for a in s.scalars(select(Artifact).where(Artifact.produced_by_run_id.in_(ids)))],
        "pr_reviews": [_row(review)],
    }
    root = Path(settings.SETTINGS.home()) / "artifacts"
    blobs = {}
    for a in rows["artifacts"]:
        f = root / a["rel_path"]
        if f.exists():
            blobs[a["sha256"]] = base64.b64encode(f.read_bytes()).decode()
    return {
        "run_id": run_id,
        "repo": review.repo,
        "number": review.number,
        "head": review.head_sha,
        "rows": json.loads(json.dumps(rows, default=str)),
        "blobs": blobs,
    }


def import_dump(
    s: Session, dump: dict[str, Any], *, compaction: tuple[int, int] | None, max_tokens: int | None = None
) -> int:
    """Put an exported failed review into the scratch database, the failed run's spec carrying `compaction`; returns the review row's id."""
    from datetime import datetime

    from sqlalchemy import DateTime

    tables: dict[str, type] = {
        "pipeline_runs": PipelineRun,
        "runs": AgentRun,
        "run_events": RunEvent,
        "artifacts": Artifact,
        "pr_reviews": PrReview,
    }
    # A resume killed earlier left its rows here (and the runs it started): clear the pipeline's rows and start from the export again.
    pid = int(dump["rows"]["pipeline_runs"][0]["id"])
    run_ids = select(AgentRun.id).where(AgentRun.pipeline_run_id == pid)
    s.execute(delete(PrReview).where(PrReview.pipeline_run_id == pid))
    s.execute(delete(Artifact).where(Artifact.produced_by_run_id.in_(run_ids)))
    s.execute(delete(RunEvent).where(RunEvent.run_id.in_(run_ids)))
    s.execute(delete(AgentRun).where(AgentRun.pipeline_run_id == pid))
    s.execute(delete(PipelineRun).where(PipelineRun.id == pid))
    s.commit()
    for name, model in tables.items():
        cols = {c.name: c for c in cast(Any, model).__table__.columns}
        rows: list[dict[str, Any]] = []
        for r in dump["rows"][name]:
            row = dict(r)
            for k, v in row.items():
                if isinstance(v, str) and isinstance(cols[k].type, DateTime):
                    row[k] = datetime.fromisoformat(v)
            if name == "runs" and row["id"] == dump["run_id"]:
                spec = json.loads(row["spec_json"])
                spec["compaction"] = (
                    {"trigger_chars": compaction[0], "keep_turns": compaction[1]} if compaction else None
                )
                if max_tokens:
                    spec["max_tokens"] = max_tokens
                row["spec_json"] = json.dumps(spec)
            rows.append(row)
        if name == "runs":  # a parent must exist before its child
            rows.sort(key=lambda r: r["id"])
        if rows:
            s.execute(insert(cast(Any, model).__table__), rows)
    s.commit()
    root = Path(settings.SETTINGS.home()) / "artifacts"
    for a in dump["rows"]["artifacts"]:
        blob = dump["blobs"].get(a["sha256"])
        if blob is not None:
            f = root / a["rel_path"]
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(base64.b64decode(blob))
    return int(dump["rows"]["pr_reviews"][0]["id"])


def dump_path(out: Path, run_id: int) -> Path:
    return out / "dumps" / f"run{run_id}.json"


def keep(out: Path, dump: dict[str, Any]) -> Path:
    p = dump_path(out, int(dump["run_id"]))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dump))
    os.chmod(p, 0o600)
    return p


def resume_one(
    *,
    arm: Any,
    dump: dict[str, Any],
    out_dir: Path,
    repos_dir: Path,
    gh: Any,
    client: Any,
    session: Session,
    token: str,
    scratch: Path,
) -> dict[str, Any]:
    """Carry one exported failed review on under `arm` and write the result file (`status` `done` or `failed`; the usage is that of the carried-on run
    and the runs before it, as the review's own total)."""
    import datetime

    from strataagent.review import bench
    from strataagent.reviewdata import replay

    repo, number, run_id = str(dump["repo"]), int(dump["number"]), int(dump["run_id"])
    started = datetime.datetime.now(datetime.UTC)
    row: dict[str, Any] = {
        "version": replay.ARM_VERSION,
        "arm": arm.config(),
        "repo": repo,
        "number": number,
        "repeat": run_id,
        "resumed_run": run_id,
        "started": started.isoformat(),
        "status": "failed",
        "detail": "",
        "findings": [],
        "usage": {},
    }
    path = replay.result_path(out_dir, arm.name, repo, number, run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        scratch.mkdir(parents=True, exist_ok=True)
        pr = gh.pull(repo, number)
        env = replay.git_env(token, scratch)
        head = str(dump["head"])
        tree = replay.checkout(repos_dir, repo, number, pr.base_sha, head, env, remote=None)
        pr_json = scratch / "pr.json"
        pr_json.write_text(
            json.dumps(
                {
                    "repo": repo,
                    "nwo": repo,
                    "pr_number": number,
                    "base": pr.base_sha,
                    "head": head,
                    "title": pr.title,
                    "body": pr.body or "",
                }
            )
        )
        import_dump(session, dump, compaction=arm.compaction, max_tokens=arm.max_tokens)
        out = bench.run_bench_task(
            session,
            env={"RB_PR_JSON": str(pr_json), "RB_REPO": str(tree), "RB_AGENT": f"resume-{arm.name}"},
            model=arm.model,
            llm_client=client,
            workdir=scratch / "work",
            passes=arm.passes,
            max_comments=arm.max_comments,
            large_prs=arm.large_prs,
            large_max_comments=arm.large_max_comments,
            report_findings=arm.report_findings,
            tool_shares=dict(arm.tool_shares),
            compaction=arm.compaction,
            max_findings=None,
            resume_failed=True,
        )
        row["findings"] = out.get("findings", [])
        row["usage"] = out.get("usage", {})
        row["status"] = "done"
    except Exception as e:  # a failed resume is a row, not a crash of the batch
        row["detail"] = f"{type(e).__name__}: {str(e)[:300]}"
    row["finished"] = datetime.datetime.now(datetime.UTC).isoformat()
    path.write_text(json.dumps(row, indent=1))
    return row
