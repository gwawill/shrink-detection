"""Tests for the Supabase tables, migration and publish step (T12), without a real Supabase."""

import io
import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select

from shrink.db.connection import normalise_url
from shrink.db.models import Base, Finding, RiskScore
from shrink.db.publish import publish

REPO = Path(__file__).resolve().parents[2]


def test_normalise_url_uses_psycopg_and_ssl():
    assert (
        normalise_url("postgresql://user:pw@host:5432/postgres")
        == "postgresql+psycopg://user:pw@host:5432/postgres?sslmode=require"
    )
    assert (
        normalise_url("postgres://u@h/db?x=1") == "postgresql+psycopg://u@h/db?x=1&sslmode=require"
    )
    assert normalise_url("postgresql://u@h/db?sslmode=disable").endswith("sslmode=disable")


@pytest.fixture(scope="module")
def migration_sql() -> str:
    """The SQL the migration would run, produced without connecting to any database."""
    buffer = io.StringIO()
    config = Config(str(REPO / "alembic.ini"), stdout=buffer, output_buffer=buffer)
    config.set_main_option("sqlalchemy.url", "postgresql://user:pw@localhost/postgres")
    command.upgrade(config, "head", sql=True)
    return buffer.getvalue()


def test_migration_switches_on_pgvector(migration_sql):
    assert "CREATE EXTENSION IF NOT EXISTS vector" in migration_sql
    assert "VECTOR(384)" in migration_sql.upper()
    assert "USING hnsw (embedding vector_cosine_ops)" in migration_sql


def test_migration_creates_every_model_table_with_every_column(migration_sql):
    for table in Base.metadata.sorted_tables:
        create = migration_sql.split(f"CREATE TABLE {table.name} (", 1)
        assert len(create) == 2, f"no CREATE TABLE for {table.name}"
        body = create[1].split(");", 1)[0]
        defined = {line.split()[0] for line in body.splitlines() if line.strip()}
        # Columns added by a later migration (for example alerts.employee_id in 0003).
        added = re.findall(rf"ALTER TABLE {table.name} ADD COLUMN (\w+)", migration_sql)
        defined |= set(added)
        for column in table.columns:
            assert column.name in defined, f"{table.name}.{column.name} missing"


# ---- publish, against an in-memory SQLite database ----------------------------------------


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[Finding.__table__, RiskScore.__table__])
    return engine


def findings_frame(n: int) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "finding_id": [f"F-{i}" for i in range(n)],
            "level": "product",
            "pattern": "one_dock",
            "warehouse_id": "W5",
            "product_id": [f"P{i:03d}" for i in range(n)],
            "employee_id": None,
            "dock_id": None,
            "to_warehouse_id": None,
            "rules": "large_gap",
            "first_date": date(2025, 2, 1),
            "last_date": date(2025, 3, 1),
            "events": pd.array([2] * n, dtype="Int64"),
            "units": pd.array([7] * n, dtype="Int64"),
            "value": [float("nan")] + [12.5] * (n - 1),  # one missing value
            "anomaly_score": float("nan"),
            "evidence": "2 short counts",
        }
    )


def scores_frame(n: int) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "warehouse_id": "W3",
            "product_id": [f"P{i:03d}" for i in range(n)],
            "snapshot_date": date(2025, 6, 29),
            "risk_score": [0.9 - i / 100 for i in range(n)],
            "risk_rank": range(1, n + 1),
            "model_name": "workspace.shrink_poc.shrink_risk_model",
            "model_version": "1",
            "scored_at": pd.Timestamp("2026-11-07 10:00"),
            "extra_column_from_databricks": "ignored",
        }
    )


def test_publish_writes_both_tables(engine):
    counts = publish(engine, findings_frame(3), scores_frame(5))
    assert counts == {"findings": 3, "risk_scores": 5}
    with engine.connect() as connection:
        first = connection.execute(select(Finding).where(Finding.finding_id == "F-0")).one()
        assert first.value is None  # pandas NaN became SQL NULL
        assert first.units == 7
        top = connection.execute(select(RiskScore).where(RiskScore.risk_rank == 1)).one()
        assert top.scored_at == datetime(2026, 11, 7, 10, 0)


def test_publishing_again_replaces_instead_of_adding(engine):
    publish(engine, findings_frame(3), scores_frame(5))
    counts = publish(engine, findings_frame(2), scores_frame(4))
    assert counts == {"findings": 2, "risk_scores": 4}


def test_publish_also_replaces_the_recent_tables_when_given():
    from shrink.db.models import RecentEvent, RecentPosition

    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine,
        tables=[t.__table__ for t in (Finding, RiskScore, RecentPosition, RecentEvent)],
    )
    positions = pd.DataFrame(
        {
            "warehouse_id": "W3",
            "product_id": "P153",
            "date": [date(2025, 6, 29), date(2025, 6, 30)],
            **{
                name: 0
                for name in (
                    "received",
                    "shipped",
                    "transferred_in",
                    "transferred_out",
                    "sold",
                    "returned",
                    "adjusted",
                )
            },
            "counted": pd.array([None, 40], dtype="Int64"),
            "gap_units": pd.array([None, 3], dtype="Int64"),
            "gap_value": [float("nan"), 720.0],
            "expected_end_of_day": 40,
            "unit_price": 240.0,  # extra column from Databricks: ignored
        }
    )
    events = pd.DataFrame(
        {
            "event_id": ["E1"],
            "event_time": [pd.Timestamp("2025-06-30 02:00")],
            "event_type": ["received"],
            "warehouse_id": ["W3"],
            "product_id": ["P153"],
            "quantity": [4],
            "unit_price": [240.0],
            "employee_id": ["EMP001"],
            "shift": ["night"],
            "dock_id": ["W3-D1"],
            "transfer_id": [None],
        }
    )
    counts = publish(engine, findings_frame(1), scores_frame(1), positions, events)
    assert counts == {"findings": 1, "risk_scores": 1, "recent_positions": 2, "recent_events": 1}
    counts = publish(
        engine, findings_frame(1), scores_frame(1), positions.iloc[:1], events.iloc[:0]
    )
    assert counts["recent_positions"] == 1 and counts["recent_events"] == 0


def test_publish_also_replaces_the_name_tables_when_given():
    """T45: products and warehouses are published so the dashboard can show names."""
    from shrink.db.models import Product, Warehouse

    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine, tables=[t.__table__ for t in (Finding, RiskScore, Product, Warehouse)]
    )
    products = pd.DataFrame(
        {
            "product_id": ["P001", "P002"],
            "name": ["Acme Rocket 4", "Acme Breeze Tee 2"],
            "category": ["running shoes", "tops"],
            "style_code": ["AB1234-001", None],  # data from before T43 has no style code
            "unit_price": [120.0, 30.0],
            "_source_file": "products.parquet",  # extra column from Databricks: ignored
        }
    )
    warehouses = pd.DataFrame(
        {
            "warehouse_id": ["W1", "W2"],
            "name": ["Acme Hub 1", "Acme Hub 2"],
            "city": ["Town 1", "Town 2"],
            # T51: a location; empty for data generated before T51.
            "latitude": [35.1495, float("nan")],
            "longitude": [-90.049, float("nan")],
        }
    )
    counts = publish(engine, findings_frame(1), scores_frame(1), None, None, products, warehouses)
    assert counts == {"findings": 1, "risk_scores": 1, "products": 2, "warehouses": 2}
    with engine.connect() as connection:
        tee = connection.execute(select(Product).where(Product.product_id == "P002")).one()
        assert tee.name == "Acme Breeze Tee 2" and tee.style_code is None
        hubs = {w.warehouse_id: w for w in connection.execute(select(Warehouse))}
        assert (hubs["W1"].latitude, hubs["W1"].longitude) == (35.1495, -90.049)
        assert hubs["W2"].latitude is None  # pandas NaN became SQL NULL
    counts = publish(engine, findings_frame(1), scores_frame(1), None, None, products.iloc[:1])
    assert counts["products"] == 1


def test_publish_also_replaces_the_site_activity_when_given():
    """T60: weekly site visits per warehouse, for ranking sites on the map; since F1 also each
    week's loss, for the dashboard's trends."""
    from shrink.db.models import SiteActivity

    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine, tables=[t.__table__ for t in (Finding, RiskScore, SiteActivity)]
    )
    activity = pd.DataFrame(
        {
            "warehouse_id": ["W1", "W1", "W2"],
            "week_start": [date(2025, 1, 1), date(2025, 1, 8), date(2025, 1, 1)],
            "visits": [4000, 4200, 2500],
            "loss_units": [3, 0, 1],
            "loss_value": [120.5, 0.0, 40.0],
        }
    )
    counts = publish(engine, findings_frame(1), scores_frame(1), None, None, None, None, activity)
    assert counts["site_activity"] == 3
    with engine.connect() as connection:
        stored = list(connection.execute(select(SiteActivity)))
    assert sum(row.visits for row in stored) == 10700
    assert sum(row.loss_value for row in stored) == 160.5  # F1: the weekly loss arrives too
    counts = publish(
        engine, findings_frame(1), scores_frame(1), None, None, None, None, activity.iloc[:1]
    )
    assert counts["site_activity"] == 1
