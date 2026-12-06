"""Merge the PR review table and the pipeline approval gates (two heads from parallel branches).

Both revisions only add tables, so the merge does nothing to the schema. It exists so Alembic has one head again.
"""

from collections.abc import Sequence

revision: str = "a7b2c9d1e0f3"
down_revision: str | Sequence[str] | None = ("f13ce541d5c5", "4d3d73c7e77a")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
