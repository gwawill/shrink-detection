"""Create site_activity: estimated weekly visits per warehouse, for ranking sites (T60).

The publish step replaces it in full on every run, like findings and risk_scores.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "site_activity",
        sa.Column("warehouse_id", sa.String(), primary_key=True),
        sa.Column("week_start", sa.Date(), primary_key=True),
        sa.Column("visits", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("site_activity")
