"""runs: claim count, when a run began waiting for plan allowance, and when to try it again

Revision ID: 4a7d2e91c5b8
Revises: 7c1e4a9b2f60
Create Date: 2027-01-01 09:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = "4a7d2e91c5b8"
down_revision = "7c1e4a9b2f60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("claims", sa.Integer(), server_default=sa.text("0"), nullable=False))
    op.add_column("runs", sa.Column("waiting_since", sa.DateTime(timezone=True), nullable=True))
    op.add_column("runs", sa.Column("not_before", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "not_before")
    op.drop_column("runs", "waiting_since")
    op.drop_column("runs", "claims")
