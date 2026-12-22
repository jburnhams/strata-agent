"""where a finding was left and whether it was acted on

Revision ID: 5d1e8a40c7f2
Revises: 6cf814a982c1
Create Date: 2026-12-22 20:40:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5d1e8a40c7f2"
down_revision: str | Sequence[str] | None = "6cf814a982c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _sequence() -> int | None:
    """SQLite's allocated-id high-water mark for rd_items, which a table rebuild resets."""
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        return None
    exists = bind.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_sequence'").scalar()
    if not exists:
        return None
    return bind.exec_driver_sql("SELECT seq FROM sqlite_sequence WHERE name = 'rd_items'").scalar()


def _restore_sequence(seq: int | None) -> None:
    if seq is None:
        return
    bind = op.get_bind()
    bind.exec_driver_sql("DELETE FROM sqlite_sequence WHERE name = 'rd_items'")
    bind.exec_driver_sql("INSERT INTO sqlite_sequence (name, seq) VALUES ('rd_items', ?)", (seq,))


def upgrade() -> None:
    """Upgrade schema: additive columns, so the table is never rebuilt."""
    with op.batch_alter_table("rd_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("original_line", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("original_start_line", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("anchor_side", sa.String(length=8), server_default="", nullable=False))
        batch_op.add_column(sa.Column("acted", sa.String(length=8), server_default="", nullable=False))
        batch_op.add_column(sa.Column("acted_head", sa.String(length=40), server_default="", nullable=False))


def downgrade() -> None:
    """Downgrade schema. SQLite rebuilds the table to drop the columns, so keep its allocated-id high-water mark."""
    seq = _sequence()
    with op.batch_alter_table("rd_items", schema=None, table_kwargs={"sqlite_autoincrement": True}) as batch_op:
        batch_op.drop_column("acted_head")
        batch_op.drop_column("acted")
        batch_op.drop_column("anchor_side")
        batch_op.drop_column("original_start_line")
        batch_op.drop_column("original_line")
    _restore_sequence(seq)
