"""Create the agent tables, and the recent slice of history the investigator reads.

recent_positions and recent_events are small copies of the last 30 days of Gold and Silver.
agent_runs, agent_steps, investigations and candidate_checks hold what the agents do and find
(specs/agent.md, section 1.2). candidate_checks is used from T31, but is created now so that
every agent table arrives in one migration.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def _run_id(primary_key: bool = False) -> sa.Column:
    # ON DELETE CASCADE: deleting a run also deletes its steps and results.
    return sa.Column(
        "run_id",
        sa.BigInteger(),
        sa.ForeignKey("agent_runs.run_id", ondelete="CASCADE"),
        primary_key=primary_key,
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "recent_positions",
        sa.Column("warehouse_id", sa.String(), primary_key=True),
        sa.Column("product_id", sa.String(), primary_key=True),
        sa.Column("date", sa.Date(), primary_key=True),
        *[
            sa.Column(name, sa.Integer(), nullable=False)
            for name in (
                "received",
                "shipped",
                "transferred_in",
                "transferred_out",
                "sold",
                "returned",
                "adjusted",
            )
        ],
        sa.Column("counted", sa.Integer()),
        sa.Column("gap_units", sa.Integer()),
        sa.Column("gap_value", sa.Float()),
        sa.Column("expected_end_of_day", sa.Integer()),
    )

    op.create_table(
        "recent_events",
        sa.Column("event_id", sa.String(), primary_key=True),
        sa.Column("event_time", sa.DateTime(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("warehouse_id", sa.String(), nullable=False),
        sa.Column("product_id", sa.String(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Float()),
        sa.Column("employee_id", sa.String()),
        sa.Column("shift", sa.String()),
        sa.Column("dock_id", sa.String()),
        sa.Column("transfer_id", sa.String()),
    )
    op.create_index("ix_recent_events_warehouse_id", "recent_events", ["warehouse_id"])

    op.create_table(
        "agent_runs",
        sa.Column("run_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("trigger", sa.String(), nullable=False),
        sa.Column("subject_type", sa.String()),
        sa.Column("subject_id", sa.String()),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("stop_reason", sa.String()),
        sa.Column("rounds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("model_calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tool_calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_agent_runs_subject_id", "agent_runs", ["subject_id"])

    op.create_table(
        "agent_steps",
        sa.Column("step_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        _run_id(),
        sa.Column("agent", sa.String(), nullable=False),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("tool_name", sa.String()),
        sa.Column("arguments", sa.JSON()),
        sa.Column("reason", sa.Text()),
        sa.Column("result_summary", sa.Text()),
        sa.Column("result_rows", sa.Integer()),
        _created_at(),
    )
    op.create_index("ix_agent_steps_run_id", "agent_steps", ["run_id"])

    op.create_table(
        "investigations",
        _run_id(primary_key=True),
        sa.Column("warehouse_id", sa.String()),
        sa.Column("product_id", sa.String()),
        sa.Column("likely_cause", sa.Text(), nullable=False),
        sa.Column("pattern", sa.String(), nullable=False),
        sa.Column("confidence", sa.String(), nullable=False),
        sa.Column("confidence_reason", sa.Text()),
        sa.Column("evidence", sa.JSON()),
        sa.Column("next_action", sa.Text()),
        sa.Column("objections_answered", sa.Text()),
    )

    op.create_table(
        "candidate_checks",
        sa.Column("check_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        _run_id(),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("hypothesis", sa.Text(), nullable=False),
        sa.Column("sql", sa.Text(), nullable=False),
        *[
            sa.Column(f"{window}_{score}", sa.Float())
            for window in ("dev", "heldout")
            for score in ("precision", "explained_loss", "overlap")
        ],
        _created_at(),
    )
    op.create_index("ix_candidate_checks_run_id", "candidate_checks", ["run_id"])


def downgrade() -> None:
    op.drop_table("candidate_checks")
    op.drop_table("investigations")
    op.drop_table("agent_steps")
    op.drop_table("agent_runs")
    op.drop_table("recent_events")
    op.drop_table("recent_positions")
