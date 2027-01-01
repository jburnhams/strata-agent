"""why an authoring run ended

Revision ID: 7c1e4a9b2f60
Revises: b3c95e17a2d4
Create Date: 2026-12-31 23:45:00

Adds the reason class of an ending that is not `done` and fills it for stored runs from what they recorded, marked
`backfill`. A run with no fact to go by stays null. Self-contained: a migration must not follow later code.
"""

import json
from collections.abc import Sequence
from typing import Any, cast

import sqlalchemy as sa
from alembic import op

revision: str = "7c1e4a9b2f60"
down_revision: str | Sequence[str] | None = "b3c95e17a2d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _reason(bind: Any, row: Any) -> str | None:
    outcome = cast(dict[str, Any], json.loads(row.outcome_json or "{}"))
    error = str(outcome.get("error") or "")
    if error == "gate_cancelled":
        return "stopped_by_person"
    events = bind.execute(
        sa.text("SELECT seq, kind, payload_json FROM run_events WHERE run_id = :run"), {"run": row.run_id}
    ).all()
    kinds = {e.kind for e in events}
    if row.status == "budget_exhausted" or error == "context_overflow" or kinds & {"budget_stop", "context_overflow"}:
        return "limit"
    broken: dict[str, int] = {}  # each reader's failures in a row at the end: a reading that worked since clears them
    for event in sorted((e for e in events if e.kind == "tool_result"), key=lambda e: e.seq):
        result = cast(dict[str, Any], json.loads(event.payload_json))
        name, failed = str(result.get("name")), cast(dict[str, Any], result.get("record") or {}).get("broken")
        if failed:
            broken[name] = int(failed)
        elif not result.get("is_error"):
            broken.pop(name, None)
    if any(n >= 2 for n in broken.values()):
        return "check_could_not_run"
    problems = [
        p.problem
        for p in bind.execute(
            sa.text("SELECT problem FROM problem_reports WHERE run_id = :run AND subject_name LIKE 'generator:%'"),
            {"run": row.run_id},
        )
    ]
    if problems:
        return "source_fault" if any(p.startswith("[fault]") for p in problems) else "wanted"
    if any(p.get("blocks_this") for p in cast(list[dict[str, Any]], outcome.get("spun_off") or [])):
        return "wanted"
    if error or outcome.get("failure_kind"):
        return "harness_fault"
    failed_reading = bind.execute(
        sa.text(
            "SELECT 1 FROM authoring_readings WHERE NOT ok AND candidate_id = ("
            "SELECT id FROM authoring_candidates WHERE authoring_run_id = :id ORDER BY version DESC LIMIT 1)"
        ),
        {"id": row.id},
    ).first()
    return "readers_disagree" if failed_reading else None


def upgrade() -> None:
    """Upgrade schema, then fill the stored runs."""
    with op.batch_alter_table("authoring_runs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("ending_reason", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("ending_reason_by", sa.String(length=16), nullable=True))
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT a.id, a.run_id, r.status, r.outcome_json FROM authoring_runs a JOIN runs r ON r.id = a.run_id "
            "WHERE r.status IN ('failed', 'blocked', 'budget_exhausted')"
        )
    ).all()
    for row in rows:
        if reason := _reason(bind, row):
            bind.execute(
                sa.text(
                    "UPDATE authoring_runs SET ending_reason = :reason, ending_reason_by = 'backfill' WHERE id = :id"
                ),
                {"reason": reason, "id": row.id},
            )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("authoring_runs", schema=None) as batch_op:
        batch_op.drop_column("ending_reason_by")
        batch_op.drop_column("ending_reason")
