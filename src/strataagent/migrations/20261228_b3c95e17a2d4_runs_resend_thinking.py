"""runs: whether a run sends the model its thinking back, and how often that happened

Revision ID: b3c95e17a2d4
Revises: d1915eb6841d
Create Date: 2026-12-28 16:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b3c95e17a2d4"
down_revision: str | Sequence[str] | None = "d1915eb6841d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("runs", sa.Column("resend_thinking", sa.Boolean(), nullable=True))
    op.add_column("runs", sa.Column("thinking_returned", sa.Integer(), server_default=sa.text("0"), nullable=False))
    op.add_column("runs", sa.Column("thinking_sent", sa.Integer(), server_default=sa.text("0"), nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("runs", "thinking_sent")
    op.drop_column("runs", "thinking_returned")
    op.drop_column("runs", "resend_thinking")
