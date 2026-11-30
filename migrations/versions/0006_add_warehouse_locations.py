"""Add latitude and longitude to warehouses, so the dashboard can put them on a map (T51).

Both may be empty: data generated before T51 has no coordinates until it is regenerated.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("warehouses", sa.Column("latitude", sa.Float()))
    op.add_column("warehouses", sa.Column("longitude", sa.Float()))


def downgrade() -> None:
    op.drop_column("warehouses", "longitude")
    op.drop_column("warehouses", "latitude")
