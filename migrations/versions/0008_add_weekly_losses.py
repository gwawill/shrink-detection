"""Add each warehouse-week's loss to site_activity, for the dashboard's trends (F1).

Gold's weekly site table already holds the units and money each warehouse's counts found
missing that week. Until the next publish the new columns are empty.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("site_activity", sa.Column("loss_units", sa.Integer(), nullable=True))
    op.add_column("site_activity", sa.Column("loss_value", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("site_activity", "loss_value")
    op.drop_column("site_activity", "loss_units")
