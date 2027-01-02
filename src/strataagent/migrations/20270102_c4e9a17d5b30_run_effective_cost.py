"""runs.effective_cost_usd: what a run was worth in money paid, plans counted at their value

Revision ID: c4e9a17d5b30
Revises: 9b3f6c1d2a47
Create Date: 2027-01-02 10:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = "c4e9a17d5b30"
down_revision = "9b3f6c1d2a47"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("effective_cost_usd", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "effective_cost_usd")
