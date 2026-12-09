"""runs.list_cost_usd: the run's cost at the list price, next to what was charged

Revision ID: 7e4b2d9a3c15
Revises: 5c3e8a7b1d42
Create Date: 2026-12-09 16:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7e4b2d9a3c15"
down_revision: str | Sequence[str] | None = "5c3e8a7b1d42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("runs", sa.Column("list_cost_usd", sa.Float(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("runs", "list_cost_usd")
