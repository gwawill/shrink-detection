"""Create the serving tables: findings, risk_scores, alerts and rag_chunks.

Revision ID: 0001
Revises:
Create Date: 2026-11-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBEDDING_DIMENSIONS = 384  # fixed here on purpose: a migration must not change later


def upgrade() -> None:
    # pgvector adds the `vector` column type used for search by meaning.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "findings",
        sa.Column("finding_id", sa.String(), primary_key=True),
        sa.Column("level", sa.String(), nullable=False),
        sa.Column("pattern", sa.String(), nullable=False),
        sa.Column("warehouse_id", sa.String()),
        sa.Column("product_id", sa.String()),
        sa.Column("employee_id", sa.String()),
        sa.Column("dock_id", sa.String()),
        sa.Column("to_warehouse_id", sa.String()),
        sa.Column("rules", sa.String()),
        sa.Column("first_date", sa.Date()),
        sa.Column("last_date", sa.Date()),
        sa.Column("events", sa.Integer()),
        sa.Column("units", sa.Integer()),
        sa.Column("value", sa.Float()),
        sa.Column("anomaly_score", sa.Float()),
        sa.Column("evidence", sa.Text()),
        sa.Column(
            "published_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    op.create_table(
        "risk_scores",
        sa.Column("warehouse_id", sa.String(), primary_key=True),
        sa.Column("product_id", sa.String(), primary_key=True),
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column("risk_score", sa.Float(), nullable=False),
        sa.Column("risk_rank", sa.Integer(), nullable=False),
        sa.Column("model_name", sa.String(), nullable=False),
        sa.Column("model_version", sa.String(), nullable=False),
        sa.Column("scored_at", sa.DateTime(), nullable=False),
        sa.Column(
            "published_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_risk_scores_risk_rank", "risk_scores", ["risk_rank"])

    op.create_table(
        "alerts",
        sa.Column("alert_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("event_id", sa.String(), nullable=False),
        sa.Column("event_time", sa.DateTime(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("warehouse_id", sa.String(), nullable=False),
        sa.Column("product_id", sa.String(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("risk_score", sa.Float(), nullable=False),
        sa.Column("model_version", sa.String(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_alerts_event_id", "alerts", ["event_id"])

    op.create_table(
        "rag_chunks",
        sa.Column("chunk_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("source_type", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("warehouse_id", sa.String()),
        sa.Column("product_id", sa.String()),
        sa.Column("chunk_date", sa.Date()),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_rag_chunks_source_id", "rag_chunks", ["source_id"])
    # An HNSW index makes "find the nearest embeddings" fast, using cosine distance.
    op.execute(
        "CREATE INDEX ix_rag_chunks_embedding ON rag_chunks "
        "USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.drop_table("rag_chunks")
    op.drop_table("alerts")
    op.drop_table("risk_scores")
    op.drop_table("findings")
