"""replay results table

Revision ID: a41c7e2b9d05
Revises: 0d568206dac3
Create Date: 2026-12-11 22:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a41c7e2b9d05"
down_revision: str | Sequence[str] | None = "0d568206dac3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "rd_replays",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("repo", sa.String(length=200), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("arm", sa.String(length=60), nullable=False),
        sa.Column("repeat", sa.Integer(), nullable=False),
        sa.Column("version", sa.String(length=12), nullable=False),
        sa.Column("head_sha", sa.String(length=40), nullable=False),
        sa.Column("arm_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("findings_json", sa.Text(), nullable=False),
        sa.Column("usage_json", sa.Text(), nullable=False),
        sa.Column("started", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished", sa.DateTime(timezone=True), nullable=True),
        sa.Column("score_json", sa.Text(), nullable=False),
        sa.Column("scored", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("scorer", sa.String(length=60), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rd_replays")),
        sa.UniqueConstraint("repo", "number", "arm", "repeat", name=op.f("uq_rd_replays_repo_number_arm_repeat")),
        sqlite_autoincrement=True,
    )
    with op.batch_alter_table("rd_replays", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_rd_replays_repo"), ["repo"], unique=False)
        batch_op.create_index(batch_op.f("ix_rd_replays_arm"), ["arm"], unique=False)

    op.create_table(
        "rd_blobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sha", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rd_blobs")),
        sa.UniqueConstraint("sha", name=op.f("uq_rd_blobs_sha")),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "rd_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_key", sa.String(length=300), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("run_name", sa.String(length=120), nullable=False),
        sa.Column("repo", sa.String(length=200), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("head_sha", sa.String(length=40), nullable=False),
        sa.Column("stage_name", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("model", sa.String(length=80), nullable=False),
        sa.Column("resolved_model", sa.String(length=80), nullable=False),
        sa.Column("system_sha", sa.String(length=64), nullable=False),
        sa.Column("user_sha", sa.String(length=64), nullable=False),
        sa.Column("transcript_sha", sa.String(length=64), nullable=False),
        sa.Column("spec_json", sa.Text(), nullable=False),
        sa.Column("outcome_json", sa.Text(), nullable=False),
        sa.Column("pipeline_json", sa.Text(), nullable=False),
        sa.Column("turns", sa.Integer(), nullable=False),
        sa.Column("tokens_in", sa.BigInteger(), nullable=False),
        sa.Column("tokens_out", sa.BigInteger(), nullable=False),
        sa.Column("cache_read", sa.BigInteger(), nullable=False),
        sa.Column("cache_write", sa.BigInteger(), nullable=False),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated", sa.DateTime(timezone=True), nullable=True),
        sa.Column("code_ref", sa.String(length=40), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rd_runs")),
        sa.UniqueConstraint("source_key", name=op.f("uq_rd_runs_source_key")),
        sqlite_autoincrement=True,
    )
    with op.batch_alter_table("rd_runs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_rd_runs_kind"), ["kind"], unique=False)
        batch_op.create_index(batch_op.f("ix_rd_runs_run_name"), ["run_name"], unique=False)
        batch_op.create_index(batch_op.f("ix_rd_runs_repo"), ["repo"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("rd_runs")
    op.drop_table("rd_blobs")
    with op.batch_alter_table("rd_replays", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_rd_replays_arm"))
        batch_op.drop_index(batch_op.f("ix_rd_replays_repo"))
    op.drop_table("rd_replays")
