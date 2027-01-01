"""pr_review_queue: when a pull request parked for plan allowance is to be taken again

Revision ID: 9b3f6c1d2a47
Revises: 4a7d2e91c5b8
Create Date: 2027-01-01 11:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = "9b3f6c1d2a47"
down_revision = "4a7d2e91c5b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("pr_review_queue", sa.Column("not_before", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("pr_review_queue", "not_before")
