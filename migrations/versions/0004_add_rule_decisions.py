"""Add status and decided_at to candidate_checks, so a manager can adopt or retire a rule.

A rule the explorer proposes starts as "proposed". A manager can adopt it ("adopted"), and later
retire it ("retired"). Daily detection runs only adopted rules (specs/agent.md, Part F, T40).
Rules saved before this migration become "proposed".

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "candidate_checks",
        sa.Column("status", sa.String(), nullable=False, server_default="proposed"),
    )
    op.add_column("candidate_checks", sa.Column("decided_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("candidate_checks", "decided_at")
    op.drop_column("candidate_checks", "status")
