"""pr review queue

Revision ID: c7d4e9b2a1f3
Revises: a41c7e2b9d05
Create Date: 2026-12-12 14:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c7d4e9b2a1f3"
down_revision: str | Sequence[str] | None = "a41c7e2b9d05"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "pr_review_queue",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("repo", sa.String(length=200), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("enqueued", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("reason", sa.String(length=200), nullable=False),
        sa.Column("claimed_by", sa.String(length=80), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("again", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pr_review_queue")),
        sa.UniqueConstraint("repo", "number", name=op.f("uq_pr_review_queue_repo_number")),
        sqlite_autoincrement=True,
    )
    with op.batch_alter_table("pr_review_queue", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_pr_review_queue_repo"), ["repo"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("pr_review_queue", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_pr_review_queue_repo"))
    op.drop_table("pr_review_queue")
