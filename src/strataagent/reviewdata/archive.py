"""The permanent record of every agent run that reviewed a pull request, wherever it ran.

Our service logs a review in the live database, but a benchmark task or a replay runs in a scratch database that is thrown
away, and even the live rows are the pipeline's working state. This module copies each review *run* (the `runs` row the agent
loop keeps, joined to its pipeline run for the repository, pull request number and head commit) into `rd_runs`, with the long
texts stored once in `rd_blobs`: the system prompt, the first message (the pull request as the reviewer saw it) and the whole
conversation. So for any pull request we have run there is a row with its head commit, the model and settings it was given,
the prompts, every finding and what it cost.

The source is anything with the agent tables: the live database, or a scratch SQLite file a benchmark or replay left behind
(`sqlite_source`). An import is repeatable: a run is found by `source_key` (kind, run name and the source's own ids)."""

import datetime
import hashlib
import json
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from strataagent import pipeline_observation
from strataagent.models import RdBlob, RdRun

Fetch = Callable[[str], Iterator[dict[str, Any]]]

QUERY = """
select r.id as run_id, r.template_name, r.stage_name, r.status, r.model, r.resolved_model, r.spec_json, r.state_json,
       r.turns, r.tokens_in, r.tokens_out, r.cache_read, r.cache_write, r.cost_usd, r.outcome_json, r.created, r.updated,
       r.pipeline_run_id, p.input_json, p.output_json, p.state_json as pipeline_state_json
from runs r left join pipeline_runs p on p.id = r.pipeline_run_id
where r.template_name like 'github.%' and r.status in ('done', 'failed', 'cancelled', 'error')
order by r.id
"""


def sqlite_source(path: Path) -> Fetch:
    """Read the agent tables of a scratch SQLite database (opened read-only)."""

    def fetch(sql: str) -> Iterator[dict[str, Any]]:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            for row in con.execute(sql):
                yield dict(row)
        finally:
            con.close()

    return fetch


def session_source(s: Session) -> Fetch:
    """Read the agent tables of the database a session is on (the live one)."""

    def fetch(sql: str) -> Iterator[dict[str, Any]]:
        for row in s.execute(text(sql)).mappings():
            yield dict(row)

    return fetch


def _when(v: Any) -> datetime.datetime | None:
    if v is None or v == "":
        return None
    t = v if isinstance(v, datetime.datetime) else datetime.datetime.fromisoformat(str(v))
    return t if t.tzinfo else t.replace(tzinfo=datetime.UTC)


def _json(v: Any) -> dict[str, Any]:
    try:
        out: Any = json.loads(v) if isinstance(v, str) and v else v
    except ValueError:
        return {}
    return cast(dict[str, Any], out) if isinstance(out, dict) else {}


class Blobs:
    """Long texts stored once by SHA-256. Remembers what it has put in or found, so a batch asks the database once."""

    def __init__(self, s: Session) -> None:
        self.s = s
        self.known: set[str] = set(s.scalars(select(RdBlob.sha)))

    def put(self, kind: str, body: str) -> str:
        if not body:
            return ""
        sha = hashlib.sha256(body.encode()).hexdigest()
        if sha not in self.known:
            self.s.add(RdBlob(sha=sha, kind=kind, text=body))
            self.known.add(sha)
        return sha


def run_row(rec: dict[str, Any], blobs: Blobs, *, kind: str, name: str, prefix: str, code_ref: str, note: str) -> RdRun:
    """One `rd_runs` row from a joined `runs` + `pipeline_runs` record (`QUERY`)."""
    spec = _json(rec["spec_json"])
    state = _json(rec["state_json"])
    pipe_in = _json(rec["input_json"])
    system = str(state.get("effective_system_prompt") or spec.pop("system_prompt", "") or "")
    spec.pop("system_prompt", None)
    first = str(spec.pop("initial_user_message", "") or "")
    messages = state.get("messages")
    outcome = rec["outcome_json"] if isinstance(rec["outcome_json"], str) else json.dumps(rec["outcome_json"] or {})
    pipe_out = _json(rec["output_json"])
    raw_pipeline_state = rec.get("pipeline_state_json")
    parsed_pipeline_state: Any = (
        json.loads(raw_pipeline_state) if isinstance(raw_pipeline_state, str) and raw_pipeline_state else {}
    )
    if not isinstance(parsed_pipeline_state, dict):
        raise ValueError("A review pipeline's state must be a JSON object.")
    pipeline_state = cast(dict[str, Any], parsed_pipeline_state)
    observed = pipeline_observation.to_archive(pipeline_state).model_dump(mode="json")
    return RdRun(
        source_key=f"{prefix}:{rec['pipeline_run_id']}:{rec['run_id']}",
        kind=kind,
        run_name=name,
        repo=str(pipe_in.get("repo", "")),
        number=int(pipe_in.get("number") or 0),
        head_sha=str(pipe_in.get("head_sha", "")),
        stage_name=f"{rec['template_name']}:{rec['stage_name'] or ''}",
        status=str(rec["status"]),
        model=str(rec["model"] or ""),
        resolved_model=str(rec["resolved_model"] or ""),
        system_sha=blobs.put("system_prompt", system),
        user_sha=blobs.put("user_message", first),
        transcript_sha=blobs.put("transcript", json.dumps(messages)) if messages else "",
        spec_json=json.dumps(spec, sort_keys=True),
        outcome_json=outcome or "{}",
        pipeline_json=json.dumps(
            {
                "input": pipe_in,
                "result": pipe_out.get("result", {}),
                "attempt": pipe_out.get("attempt"),
                "observation": observed,
            },
            sort_keys=True,
        ),
        turns=int(rec["turns"] or 0),
        tokens_in=int(rec["tokens_in"] or 0),
        tokens_out=int(rec["tokens_out"] or 0),
        cache_read=int(rec["cache_read"] or 0),
        cache_write=int(rec["cache_write"] or 0),
        cost_usd=float(rec["cost_usd"] or 0),
        created=_when(rec["created"]),
        updated=_when(rec["updated"]),
        code_ref=code_ref,
        note=note,
    )


def archive(
    s: Session,
    fetch: Fetch,
    *,
    kind: str,
    name: str,
    prefix: str | None = None,
    code_ref: str = "",
    note: str = "",
    every: int = 25,
) -> int:
    """Copy the runs `fetch` yields that `rd_runs` does not hold yet; commit every `every` runs. Returns how many were added."""
    prefix = prefix or f"{kind}:{name}"
    have = set(s.scalars(select(RdRun.source_key).where(RdRun.kind == kind, RdRun.run_name == name)))
    blobs = Blobs(s)
    added = 0
    for rec in fetch(QUERY):
        key = f"{prefix}:{rec['pipeline_run_id']}:{rec['run_id']}"
        if key in have:
            continue
        s.add(run_row(rec, blobs, kind=kind, name=name, prefix=prefix, code_ref=code_ref, note=note))
        have.add(key)
        added += 1
        if added % every == 0:
            s.commit()
    s.commit()
    return added
