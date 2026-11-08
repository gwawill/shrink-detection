"""The four Supabase tables, as SQLAlchemy classes.

| Table       | One row is...                                   | Written by            |
|-------------|-------------------------------------------------|-----------------------|
| findings    | one finding from gold_shrink_findings           | the publish step      |
| risk_scores | one warehouse + product risk score              | the publish step      |
| alerts      | one high-risk live event                        | live consumer (T14)   |
| rag_chunks  | one piece of text and its embedding, for search | RAG index (T15)       |

The tables themselves are created by the Alembic migration in `migrations/`, not by this file;
this file is how Python code reads and writes them.
"""

from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, Date, DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Size of one embedding (a list of this many numbers). It matches the small fastembed model
# used for the search index (BAAI/bge-small-en-v1.5); changing the model means a new migration.
EMBEDDING_DIMENSIONS = 384


class Base(DeclarativeBase):
    pass


class Finding(Base):
    __tablename__ = "findings"

    finding_id: Mapped[str] = mapped_column(String, primary_key=True)
    level: Mapped[str] = mapped_column(String)
    pattern: Mapped[str] = mapped_column(String)
    warehouse_id: Mapped[str | None] = mapped_column(String)
    product_id: Mapped[str | None] = mapped_column(String)
    employee_id: Mapped[str | None] = mapped_column(String)
    dock_id: Mapped[str | None] = mapped_column(String)
    to_warehouse_id: Mapped[str | None] = mapped_column(String)
    rules: Mapped[str | None] = mapped_column(String)
    first_date: Mapped[date | None] = mapped_column(Date)
    last_date: Mapped[date | None] = mapped_column(Date)
    events: Mapped[int | None] = mapped_column(Integer)
    units: Mapped[int | None] = mapped_column(Integer)
    value: Mapped[float | None] = mapped_column(Float)
    anomaly_score: Mapped[float | None] = mapped_column(Float)
    evidence: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class RiskScore(Base):
    __tablename__ = "risk_scores"

    warehouse_id: Mapped[str] = mapped_column(String, primary_key=True)
    product_id: Mapped[str] = mapped_column(String, primary_key=True)
    snapshot_date: Mapped[date] = mapped_column(Date)
    risk_score: Mapped[float] = mapped_column(Float)
    risk_rank: Mapped[int] = mapped_column(Integer, index=True)
    model_name: Mapped[str] = mapped_column(String)
    model_version: Mapped[str] = mapped_column(String)
    scored_at: Mapped[datetime] = mapped_column(DateTime)
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Alert(Base):
    __tablename__ = "alerts"

    alert_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String, index=True)
    event_time: Mapped[datetime] = mapped_column(DateTime)
    event_type: Mapped[str] = mapped_column(String)
    warehouse_id: Mapped[str] = mapped_column(String)
    product_id: Mapped[str] = mapped_column(String)
    quantity: Mapped[int] = mapped_column(Integer)
    risk_score: Mapped[float] = mapped_column(Float)
    model_version: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RagChunk(Base):
    __tablename__ = "rag_chunks"

    chunk_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source_type: Mapped[str] = mapped_column(String)  # incident_note, procedure, finding
    source_id: Mapped[str] = mapped_column(String, index=True)
    warehouse_id: Mapped[str | None] = mapped_column(String)
    product_id: Mapped[str | None] = mapped_column(String)
    chunk_date: Mapped[date | None] = mapped_column(Date)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
