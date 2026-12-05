"""Tests for losses week by week, GET /trend (F1)."""

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert
from sqlalchemy.pool import StaticPool

from shrink.api.app import create_app
from shrink.db.models import Base, SiteActivity


def client_with(rows, tables=(SiteActivity,)):
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine, tables=[t.__table__ for t in tables])
    if rows:
        with engine.begin() as c:
            c.execute(insert(SiteActivity), rows)
    return TestClient(create_app(lambda: engine, lambda: None))


def week(warehouse, day, units, value, visits=1000):
    return {
        "warehouse_id": warehouse,
        "week_start": day,
        "visits": visits,
        "loss_units": units,
        "loss_value": value,
    }


def test_each_week_adds_up_the_warehouses_oldest_first():
    client = client_with(
        [
            week("W2", date(2025, 1, 8), 1, 40.0),
            week("W1", date(2025, 1, 8), 3, 120.5),
            week("W1", date(2025, 1, 1), 0, 0.0),
            week("W2", date(2025, 1, 1), 2, 60.25),
        ]
    )
    weeks = client.get("/trend").json()["weeks"]
    assert [w["week_start"] for w in weeks] == ["2025-01-01", "2025-01-08"]
    first, second = weeks
    assert (first["loss_units"], first["loss_value"]) == (2, 60.25)
    assert first["by_warehouse"] == {"W1": 0.0, "W2": 60.25}
    assert (second["loss_units"], second["loss_value"]) == (4, 160.5)
    assert second["by_warehouse"] == {"W1": 120.5, "W2": 40.0}
    # G1: each warehouse's units too, so a filtered chart can show them.
    assert first["units_by_warehouse"] == {"W1": 0, "W2": 2}
    assert second["units_by_warehouse"] == {"W1": 3, "W2": 1}


def test_weeks_not_filled_in_yet_are_left_out():
    """Before the next publish, rows from T60 have visits but no loss: no trend yet."""
    client = client_with(
        [
            week("W1", date(2025, 1, 1), None, None),
            week("W1", date(2025, 1, 8), 5, 75.0),
        ]
    )
    weeks = client.get("/trend").json()["weeks"]
    assert [w["week_start"] for w in weeks] == ["2025-01-08"]


def test_an_empty_list_before_the_table_exists():
    """Trends are extra: without the table (or migration 0008) the answer is empty, not 500."""
    response = client_with([], tables=()).get("/trend")
    assert response.status_code == 200
    assert response.json() == {"weeks": []}
