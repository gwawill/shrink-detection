"""The Supabase tables, as SQLAlchemy classes.

| Table            | One row is...                                   | Written by            |
|------------------|-------------------------------------------------|-----------------------|
| findings         | one finding from gold_shrink_findings           | the publish step      |
| risk_scores      | one warehouse + product risk score              | the publish step      |
| products         | one product's name, category and style code     | the publish step      |
| warehouses       | one warehouse's name and city                   | the publish step      |
| site_activity    | one warehouse-week's estimated site visits      | the publish step      |
| alerts           | one high-risk live event                        | live consumer (T14)   |
| rag_chunks       | one piece of text and its embedding, for search | RAG index (T15)       |
| recent_positions | one warehouse + product + day, last 30 days     | the publish step      |
| recent_events    | one stock event (not a sale), last 30 days      | the publish step      |
| agent_runs       | one run of an agent or a team                   | the agents (T25)      |
| agent_steps      | one step an agent took, for the timeline        | the agents (T25)      |
| investigations   | one case file                                   | the agents (T25)      |
| candidate_checks | one rule proposed by the discovery agent        | the explorer (T31)    |

The tables themselves are created by the Alembic migration in `migrations/`, not by this file;
this file is how Python code reads and writes them.
"""

from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    BigInteger,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Size of one embedding (a list of this many numbers). It matches the small fastembed model
# used for the search index (BAAI/bge-small-en-v1.5); changing the model means a new migration.
EMBEDDING_DIMENSIONS = 384


class Base(DeclarativeBase):
    pass


# A number id that fills itself in. Postgres uses BIGINT; the SQLite test database needs the
# plain INTEGER type for that, so tests get INTEGER and Supabase still gets BIGINT.
AutoId = BigInteger().with_variant(Integer, "sqlite")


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


class Product(Base):
    """One product's name and details, so the dashboard can show names next to ids (T45)."""

    __tablename__ = "products"

    product_id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    category: Mapped[str] = mapped_column(String)
    style_code: Mapped[str | None] = mapped_column(String)  # empty for data from before T43
    unit_price: Mapped[float] = mapped_column(Float)


class Warehouse(Base):
    """One warehouse's name, city (T45) and location on the map (T51)."""

    __tablename__ = "warehouses"

    warehouse_id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    city: Mapped[str] = mapped_column(String)
    # Empty for data generated before T51.
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)


class SiteActivity(Base):
    """One warehouse-week's estimated visits to the whole site (T60), for ranking sites, and
    since F1 the units and money its counts found missing that week, for the dashboard's
    trends. Both come from Gold's weekly site table."""

    __tablename__ = "site_activity"

    warehouse_id: Mapped[str] = mapped_column(String, primary_key=True)
    week_start: Mapped[date] = mapped_column(Date, primary_key=True)
    visits: Mapped[int] = mapped_column(Integer)
    loss_units: Mapped[int | None] = mapped_column(Integer)  # F1
    loss_value: Mapped[float | None] = mapped_column(Float)  # F1


class Alert(Base):
    __tablename__ = "alerts"

    alert_id: Mapped[int] = mapped_column(AutoId, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String, index=True)
    event_time: Mapped[datetime] = mapped_column(DateTime)
    event_type: Mapped[str] = mapped_column(String)
    warehouse_id: Mapped[str] = mapped_column(String)
    product_id: Mapped[str] = mapped_column(String)
    quantity: Mapped[int] = mapped_column(Integer)
    risk_score: Mapped[float] = mapped_column(Float)
    model_version: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Added in T26 (migration 0003), so the investigator can follow them from a live alert.
    employee_id: Mapped[str | None] = mapped_column(String)
    shift: Mapped[str | None] = mapped_column(String)
    dock_id: Mapped[str | None] = mapped_column(String)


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


# ---- The recent slice of history the investigator reads (specs/agent.md, section 2.4) -------


class RecentPosition(Base):
    """The last 30 days of gold_daily_position."""

    __tablename__ = "recent_positions"

    warehouse_id: Mapped[str] = mapped_column(String, primary_key=True)
    product_id: Mapped[str] = mapped_column(String, primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    received: Mapped[int] = mapped_column(Integer)
    shipped: Mapped[int] = mapped_column(Integer)
    transferred_in: Mapped[int] = mapped_column(Integer)
    transferred_out: Mapped[int] = mapped_column(Integer)
    sold: Mapped[int] = mapped_column(Integer)
    returned: Mapped[int] = mapped_column(Integer)
    adjusted: Mapped[int] = mapped_column(Integer)
    counted: Mapped[int | None] = mapped_column(Integer)
    gap_units: Mapped[int | None] = mapped_column(Integer)
    gap_value: Mapped[float | None] = mapped_column(Float)
    expected_end_of_day: Mapped[int | None] = mapped_column(Integer)


class RecentEvent(Base):
    """The last 30 days of Silver events, without `sold` events (80% of all, little signal)."""

    __tablename__ = "recent_events"

    event_id: Mapped[str] = mapped_column(String, primary_key=True)
    event_time: Mapped[datetime] = mapped_column(DateTime)
    event_type: Mapped[str] = mapped_column(String)
    warehouse_id: Mapped[str] = mapped_column(String, index=True)
    product_id: Mapped[str] = mapped_column(String)
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[float | None] = mapped_column(Float)
    employee_id: Mapped[str | None] = mapped_column(String)
    shift: Mapped[str | None] = mapped_column(String)
    dock_id: Mapped[str | None] = mapped_column(String)
    transfer_id: Mapped[str | None] = mapped_column(String)


# ---- What the agents write (specs/agent.md, section 1.2) -------------------------------------


class AgentRun(Base):
    __tablename__ = "agent_runs"

    run_id: Mapped[int] = mapped_column(AutoId, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String)  # investigation, team_investigation, discovery
    trigger: Mapped[str] = mapped_column(String)  # batch, live, manual
    subject_type: Mapped[str | None] = mapped_column(String)  # alert, risk_score, finding
    subject_id: Mapped[str | None] = mapped_column(String, index=True)
    status: Mapped[str] = mapped_column(String)  # running, finished, unfinished, failed
    stop_reason: Mapped[str | None] = mapped_column(String)
    rounds: Mapped[int] = mapped_column(Integer, default=0)
    model_calls: Mapped[int] = mapped_column(Integer, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentStep(Base):
    __tablename__ = "agent_steps"

    step_id: Mapped[int] = mapped_column(AutoId, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("agent_runs.run_id", ondelete="CASCADE"), index=True
    )
    agent: Mapped[str] = mapped_column(String)
    round: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String)  # tool_call, result, reminder, error
    tool_name: Mapped[str | None] = mapped_column(String)
    arguments: Mapped[dict | None] = mapped_column(JSON)
    reason: Mapped[str | None] = mapped_column(Text)
    result_summary: Mapped[str | None] = mapped_column(Text)
    result_rows: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Investigation(Base):
    """The case file at the end of an investigation (specs/agent.md, section 2.2)."""

    __tablename__ = "investigations"

    run_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("agent_runs.run_id", ondelete="CASCADE"), primary_key=True
    )
    warehouse_id: Mapped[str | None] = mapped_column(String)
    product_id: Mapped[str | None] = mapped_column(String)
    likely_cause: Mapped[str] = mapped_column(Text)
    pattern: Mapped[str] = mapped_column(String)
    confidence: Mapped[str] = mapped_column(String)
    confidence_reason: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[list | None] = mapped_column(JSON)
    next_action: Mapped[str | None] = mapped_column(Text)
    objections_answered: Mapped[str | None] = mapped_column(Text)  # Part C only


class CandidateCheck(Base):
    """A rule the discovery agent proposes, with its backtest scores (Part D, T31)."""

    __tablename__ = "candidate_checks"

    check_id: Mapped[int] = mapped_column(AutoId, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("agent_runs.run_id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String)
    hypothesis: Mapped[str] = mapped_column(Text)
    sql: Mapped[str] = mapped_column(Text)
    dev_precision: Mapped[float | None] = mapped_column(Float)
    dev_explained_loss: Mapped[float | None] = mapped_column(Float)
    dev_overlap: Mapped[float | None] = mapped_column(Float)
    heldout_precision: Mapped[float | None] = mapped_column(Float)
    heldout_explained_loss: Mapped[float | None] = mapped_column(Float)
    heldout_overlap: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # A manager's decision (T40, migration 0004): proposed, adopted or retired.
    status: Mapped[str] = mapped_column(String, server_default="proposed")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
