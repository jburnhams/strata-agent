"""link findings to github reviews

Revision ID: 3b625ffe274b
Revises: a0515a984e94
Create Date: 2026-12-20 19:52:19.434523

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3b625ffe274b"
down_revision: str | Sequence[str] | None = "a0515a984e94"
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
    """Upgrade schema: an additive column and index, so the table is never rebuilt."""
    with op.batch_alter_table("rd_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("github_review_id", sa.BigInteger(), nullable=True))
        batch_op.create_index("idx_items_github_review", ["github_review_id"], unique=False)


def downgrade() -> None:
    """Downgrade schema. SQLite rebuilds the table to drop the column, so keep its allocated-id high-water mark."""
    seq = _sequence()
    with op.batch_alter_table("rd_items", schema=None, table_kwargs={"sqlite_autoincrement": True}) as batch_op:
        batch_op.drop_index("idx_items_github_review")
        batch_op.drop_column("github_review_id")
    _restore_sequence(seq)
