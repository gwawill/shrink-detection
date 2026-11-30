"""Create products and warehouses, so the dashboard can show names next to ids (T45).

Both are small reference tables that the publish step replaces in full on every run, like
findings and risk_scores.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "products",
        sa.Column("product_id", sa.String(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("style_code", sa.String()),
        sa.Column("unit_price", sa.Float(), nullable=False),
    )
    op.create_table(
        "warehouses",
        sa.Column("warehouse_id", sa.String(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("city", sa.String(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("warehouses")
    op.drop_table("products")
