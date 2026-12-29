"""Findings reported as the review goes (`ReportFindings`), instead of all at once in `Complete`.

A large pull request's reviewer used to hold every finding until its last call, so a run that hit the output cap while writing them (`finish length`), ran
out of budget or died lost all of them, and a long array was one chance to get every anchor right. Each call here records a few findings, each with a ref
(F1, F2, ...) that the answer repeats along with the refs recorded so far, so the model can see what it has already reported and withdraw one by its ref.

The record is `run_events` rows of kind `finding` / `finding_withdrawn` on the run (and the runs it continues): nothing new in the schema, and it survives a
restart or a resume with the run. Their `seq` is negative so it never collides with the engine's own counter. `collect` folds them into the stage's outcome."""

import datetime
import json
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent.models import AgentRun, RunEvent
from strataagent.review import findings
from strataagent.review.diff import ReviewDiff

BATCH_MAX = 5  # findings in one call: a large pull request needs a handful of calls, not one for each
FINDING = "finding"
WITHDRAWN = "finding_withdrawn"


def _chain(s: Session, run_id: int) -> list[int]:
    """The run and the runs it continues (its parent, or the run it was carried on from), oldest first."""
    ids: list[int] = []
    cur: int | None = run_id
    while cur is not None and cur not in ids:
        ids.insert(0, cur)
        row = s.get(AgentRun, cur)
        if row is None:
            break
        # A run carried on after a failure (`engine.continue_run`) names the run it took over in its state, not as its parent.
        carried = json.loads(row.state_json).get("continued_from")
        cur = row.parent_run_id if row.parent_run_id is not None else (int(carried) if carried else None)
    return ids


def recorded(s: Session, run_id: int) -> dict[str, dict[str, Any]]:
    """The findings reported so far by ref, those withdrawn left out."""
    ids = _chain(s, run_id)
    rows = s.scalars(
        select(RunEvent)
        .where(RunEvent.run_id.in_(ids), RunEvent.kind.in_((FINDING, WITHDRAWN)))
        .order_by(RunEvent.run_id, RunEvent.id)
    ).all()
    order = {rid: n for n, rid in enumerate(ids)}
    out: dict[str, dict[str, Any]] = {}
    for row in sorted(rows, key=lambda r: (order[r.run_id], r.id)):
        payload = cast(dict[str, Any], json.loads(row.payload_json))
        if row.kind == FINDING:
            out[str(payload["ref"])] = cast(dict[str, Any], payload["finding"])
        else:
            out.pop(str(payload["ref"]), None)
    return out


def _key(f: dict[str, Any]) -> tuple[str, int, str]:
    return (str(f.get("path")), int(f.get("line") or 0), str(f.get("title") or "").lower())


def _next_ref(s: Session, run_id: int) -> int:
    n = 0
    for row in s.scalars(
        select(RunEvent.payload_json).where(RunEvent.run_id.in_(_chain(s, run_id)), RunEvent.kind == FINDING)
    ):
        n = max(n, int(str(json.loads(row)["ref"]).lstrip("F")))
    return n + 1


def _add(s: Session, run_id: int, kind: str, payload: dict[str, Any]) -> None:
    low = (
        s.scalar(
            select(RunEvent.seq).where(RunEvent.run_id == run_id, RunEvent.seq < 0).order_by(RunEvent.seq).limit(1)
        )
        or 0
    )
    s.add(
        RunEvent(
            run_id=run_id,
            seq=int(low) - 1,
            kind=kind,
            payload_json=json.dumps(payload, sort_keys=True),
            created=datetime.datetime.now(datetime.UTC),
        )
    )


def report(
    s: Session, run_id: int, diff: ReviewDiff, args: dict[str, Any], *, max_findings: int | None = None
) -> tuple[str, bool]:
    """Record the valid findings of one call and answer with what was recorded, what was refused and why, and the refs held so far.
    The text, and whether the call recorded nothing and refused something (an error to the model)."""
    have = recorded(s, run_id)
    lines: list[str] = []
    withdraw = args.get("withdraw")
    for ref in cast(list[Any], withdraw) if isinstance(withdraw, list) else []:
        if str(ref) in have:
            _add(s, run_id, WITHDRAWN, {"ref": str(ref)})
            have.pop(str(ref))
            lines.append(f"withdrew {ref}")
        else:
            lines.append(f"cannot withdraw {ref}: no such finding")
    raw = args.get("findings")
    items = cast(list[Any], raw) if isinstance(raw, list) else []
    if raw is not None and not isinstance(raw, list):
        lines.append("`findings` must be a list")
    if len(items) > BATCH_MAX:
        lines.append(
            f"{len(items)} findings in one call: only the first {BATCH_MAX} were considered; send the rest in another call"
        )
        items = items[:BATCH_MAX]
    seen = {_key(f) for f in have.values()}
    nxt = _next_ref(s, run_id)
    taken = 0
    refused = 0
    for n, item in enumerate(items, start=1):
        if max_findings is not None and len(have) >= max_findings:
            lines.append(
                f"finding {n} not recorded: {max_findings} findings are held already; withdraw a weaker one first"
            )
            refused += 1
            continue
        problems = findings.gate(
            diff, {"findings": [item]}
        )  # which also puts it where a comment can go (`findings.place`)
        found, _ = findings.parse_findings([item])
        if problems:
            refused += 1
            lines.extend(
                f"finding {n} not recorded: {p.split(': ', 1)[-1] if p.startswith('finding 1: ') else p}"
                for p in problems
            )
            continue
        f = found[0].model_dump(mode="json", exclude_none=True)
        if _key(f) in seen:
            lines.append(f"finding {n} not recorded: repeats an earlier finding at {f['path']}:{f['line']}")
            refused += 1
            continue
        ref = f"F{nxt}"
        nxt += 1
        _add(s, run_id, FINDING, {"ref": ref, "finding": f})
        have[ref] = f
        seen.add(_key(f))
        taken += 1
        lines.append(f"recorded {ref}: {f['path']}:{f['line']} {f['title']}")
    held = "; ".join(f"{r} {f['path']}:{f['line']} {f['title']}" for r, f in have.items()) or "none"
    lines.append(f"Held so far ({len(have)}): {held}.")
    return "\n".join(lines), taken == 0 and refused > 0


def collect(s: Session, run: AgentRun, outcome: dict[str, Any]) -> dict[str, Any]:
    """The stage's outcome with the findings reported along the way added to those `Complete` carried (a run that never finished keeps them too)."""
    held = list(recorded(s, run.id).values())
    if not held:
        return outcome
    final = outcome.get("findings")
    merged = list(held)
    seen = {_key(f) for f in held}
    for f in cast(list[Any], final) if isinstance(final, list) else []:
        if isinstance(f, dict) and _key(cast(dict[str, Any], f)) not in seen:
            merged.append(cast(dict[str, Any], f))
    return {**outcome, "findings": merged}
