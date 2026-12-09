"""run lease: a claim on a step that outlives its transaction

Revision ID: 5c3e8a7b1d42
Revises: dbd241a4bf34
Create Date: 2026-12-09 11:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5c3e8a7b1d42"
down_revision: str | Sequence[str] | None = "dbd241a4bf34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("runs", sa.Column("lease_token", sa.String(length=40), nullable=True))
    op.add_column("runs", sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("runs", "lease_until")
    op.drop_column("runs", "lease_token")
