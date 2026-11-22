"""Add employee_id, shift and dock_id to alerts.

The live consumer already has these from each event. Saving them lets the investigator follow
those threads from a live alert (specs/agent.md, section 2.4). Alerts written before this
migration keep empty values in the new columns.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_COLUMNS = ("employee_id", "shift", "dock_id")


def upgrade() -> None:
    for name in NEW_COLUMNS:
        op.add_column("alerts", sa.Column(name, sa.String()))


def downgrade() -> None:
    for name in reversed(NEW_COLUMNS):
        op.drop_column("alerts", name)
