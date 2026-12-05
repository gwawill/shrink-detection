"""Tests for the map's data, GET /map (T52: FR-37)."""

from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert
from sqlalchemy.pool import StaticPool

from shrink.api.app import create_app
from shrink.api.map_data import _add_area_crime
from shrink.db.models import (
    Alert,
    Base,
    Finding,
    RecentEvent,
    RiskScore,
    SiteActivity,
    Warehouse,
)
from shrink.shared.area_crime import load_area_crime


def finding(finding_id, level, pattern, warehouse_id, value, units, **extra):
    row = {
        "finding_id": finding_id,
        "level": level,
        "pattern": pattern,
        "warehouse_id": warehouse_id,
        "product_id": None,
        "employee_id": None,
        "dock_id": None,
        "to_warehouse_id": None,
        "rules": None,
        "first_date": date(2025, 3, 1),
        "last_date": date(2025, 5, 1),
        "events": 2,
        "units": units,
        "value": value,
        "anomaly_score": None,
        "evidence": "evidence",
    }
    row.update(extra)
    return row


def score(warehouse_id, product_id, risk, rank):
    return {
        "warehouse_id": warehouse_id,
        "product_id": product_id,
        "snapshot_date": date(2025, 6, 30),
        "risk_score": risk,
        "risk_rank": rank,
        "model_name": "m",
        "model_version": "1",
        "scored_at": datetime(2025, 6, 30),
    }


def transfer_leg(event_id, transfer_id, event_type, warehouse_id):
    return {
        "event_id": event_id,
        "event_time": datetime(2025, 6, 20, 10),
        "event_type": event_type,
        "warehouse_id": warehouse_id,
        "product_id": "P001",
        "quantity": 5,
        "transfer_id": transfer_id,
    }


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    models = (Finding, RiskScore, Alert, Warehouse, RecentEvent, SiteActivity)
    Base.metadata.create_all(engine, tables=[m.__table__ for m in models])
    with engine.begin() as c:
        c.execute(
            insert(Warehouse),
            [
                {"warehouse_id": "W1", "name": "Hub 1", "city": "Memphis",
                 "latitude": 35.1495, "longitude": -90.049},
                {"warehouse_id": "W2", "name": "Hub 2", "city": "Dallas",
                 "latitude": 32.7767, "longitude": -96.797},
                {"warehouse_id": "W3", "name": "Hub 3", "city": "Reno",
                 "latitude": 39.5296, "longitude": -119.8138},
            ],
        )  # fmt: skip
        c.execute(
            insert(Finding),
            [
                finding("F1", "product", "many_small_losses", "W1", 100.0, 5, product_id="P001"),
                finding("F2", "product", "unexplained", "W1", 50.0, 2, product_id="P002"),
                finding("F3", "product", "one_dock", "W2", 30.0, 1, product_id="P003"),
                finding("PW1", "warehouse", "many_small_losses", "W1", 150.0, 7),
                finding("D1", "dock", "one_dock", "W2", 30.0, 1, dock_id="W2-D1"),
                # A write-off pattern: its loss leaves no count gap, so no product findings.
                finding("E1", "employee", "employee_writeoffs", "W3", 400.0, 20,
                        employee_id="EMP001"),
                finding(
                    "R1", "route", "transfer_mismatch", "W1", 90.0, 9,
                    to_warehouse_id="W2", events=3,
                ),
            ],
        )  # fmt: skip
        c.execute(
            insert(RiskScore),
            [score("W1", "P001", 0.9, 1), score("W2", "P003", 0.7, 2), score("W1", "P002", 0.5, 3)],
        )
        c.execute(
            insert(Alert),
            [
                {
                    "event_id": "L1",
                    "event_time": datetime(2025, 7, 1),
                    "event_type": "counted",
                    "warehouse_id": "W2",
                    "product_id": "P003",
                    "quantity": 4,
                    "risk_score": 0.85,
                    "model_version": "1",
                }
            ],
        )
        c.execute(
            insert(RecentEvent),
            [
                transfer_leg("E1", "T1", "transferred_out", "W1"),
                transfer_leg("E2", "T1", "transferred_in", "W2"),
                transfer_leg("E3", "T2", "transferred_out", "W1"),
                transfer_leg("E4", "T2", "transferred_in", "W2"),
                transfer_leg("E5", "T3", "transferred_out", "W3"),
                transfer_leg("E6", "T3", "transferred_in", "W1"),
            ],
        )
    test_client = TestClient(create_app(lambda: engine, lambda: None))
    test_client.engine = engine  # F3: lets a test watch the connections
    return test_client


def test_each_warehouse_has_its_place_and_totals(client):
    warehouses = {w["warehouse_id"]: w for w in client.get("/map").json()["warehouses"]}
    w1 = warehouses["W1"]
    assert (w1["latitude"], w1["longitude"]) == (35.1495, -90.049)
    assert w1["name"] == "Hub 1" and w1["city"] == "Memphis"
    # The loss counts like the "Stock lost" headline: the pattern findings (warehouse 150 and
    # route 90; they already cover their products), plus the unexplained product (50). The
    # expensive product F1 is inside the warehouse pattern, so it is not counted twice.
    assert (w1["lost_value"], w1["lost_units"]) == (290.0, 18)
    assert w1["findings"] == 2  # two products came up short
    assert w1["patterns"] == ["many_small_losses", "transfer_mismatch"]
    assert (w1["top_risk"], w1["alerts"]) == (0.9, 0)
    w2 = warehouses["W2"]
    assert (w2["lost_value"], w2["alerts"], w2["top_risk"]) == (30.0, 1, 0.7)


def test_a_loss_with_no_count_gap_still_counts(client):
    """Fake write-offs are recorded, so no count comes up short, but the money is still lost."""
    w3 = next(w for w in client.get("/map").json()["warehouses"] if w["warehouse_id"] == "W3")
    assert (w3["lost_value"], w3["lost_units"], w3["findings"]) == (400.0, 20, 0)
    assert w3["patterns"] == ["employee_writeoffs"]


def test_a_warehouse_with_nothing_to_report_still_appears_with_zeros():
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    models = (Finding, RiskScore, Alert, Warehouse, RecentEvent, SiteActivity)
    Base.metadata.create_all(engine, tables=[m.__table__ for m in models])
    with engine.begin() as c:
        c.execute(
            insert(Warehouse),
            [{"warehouse_id": "W9", "name": "Quiet Hub", "city": "Reno",
              "latitude": 39.5296, "longitude": -119.8138}],
        )  # fmt: skip
    body = TestClient(create_app(lambda: engine, lambda: None)).get("/map").json()
    (w9,) = body["warehouses"]
    assert w9["latitude"] == 39.5296
    assert (w9["lost_value"], w9["findings"], w9["alerts"]) == (0.0, 0, 0)
    assert w9["patterns"] == [] and w9["top_risk"] is None


def test_routes_mark_only_the_flagged_one_as_short(client):
    body = client.get("/map").json()
    routes = {(r["from_warehouse_id"], r["to_warehouse_id"]): r for r in body["routes"]}
    assert set(routes) == {("W1", "W2"), ("W3", "W1")}
    short = routes[("W1", "W2")]
    assert short["short"] and short["recent_transfers"] == 2
    assert (short["short_transfers"], short["units_lost"], short["value_lost"]) == (3, 9, 90.0)
    normal = routes[("W3", "W1")]
    assert not normal["short"] and normal["recent_transfers"] == 1 and normal["units_lost"] == 0


def test_an_empty_database_gives_an_empty_map():
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    models = (Finding, RiskScore, Alert, Warehouse, RecentEvent, SiteActivity)
    Base.metadata.create_all(engine, tables=[m.__table__ for m in models])
    body = TestClient(create_app(lambda: engine, lambda: None)).get("/map").json()
    assert body == {"warehouses": [], "routes": []}


def test_an_unpublished_location_falls_back_to_the_city():
    """T53: until the pipeline publishes a warehouse's location, the map uses its city's."""
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    models = (Finding, RiskScore, Alert, Warehouse, RecentEvent, SiteActivity)
    Base.metadata.create_all(engine, tables=[m.__table__ for m in models])
    with engine.begin() as c:
        c.execute(
            insert(Warehouse),
            [
                {"warehouse_id": "W1", "name": "Hub", "city": "Memphis"},
                {"warehouse_id": "W2", "name": "Hub", "city": "Nowhere"},
            ],
        )
    body = TestClient(create_app(lambda: engine, lambda: None)).get("/map").json()
    w1, w2 = body["warehouses"]
    assert (w1["latitude"], w1["longitude"], w1["location_from_city"]) == (35.1495, -90.049, True)
    assert (w2["latitude"], w2["location_from_city"]) == (None, False)


def test_sites_are_ranked_by_activity_and_by_loss_per_visit():
    """T60: average weekly visits, activity rank (1 = busiest), and money lost per 1,000 visits
    (money lost divided by all visits, times 1,000) with its rank (1 = worst)."""
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    models = (Finding, RiskScore, Alert, Warehouse, RecentEvent, SiteActivity)
    Base.metadata.create_all(engine, tables=[m.__table__ for m in models])
    with engine.begin() as c:
        c.execute(
            insert(Warehouse),
            [
                {"warehouse_id": w, "name": f"Hub {w}", "city": "Memphis"}
                for w in ("W1", "W2", "W3")
            ],
        )
        # W1: busy and loses a lot in total; W2: quiet but loses more per visit; W3: no activity.
        c.execute(
            insert(Finding),
            [
                finding("PW1", "warehouse", "many_small_losses", "W1", 3000.0, 30),
                finding("PW2", "warehouse", "one_dock", "W2", 2000.0, 20),
                finding("PW3", "warehouse", "one_dock", "W3", 500.0, 5),
            ],
        )
        c.execute(
            insert(SiteActivity),
            [
                {"warehouse_id": "W1", "week_start": date(2025, 1, 1), "visits": 4000},
                {"warehouse_id": "W1", "week_start": date(2025, 1, 8), "visits": 6000},
                {"warehouse_id": "W2", "week_start": date(2025, 1, 1), "visits": 1000},
                {"warehouse_id": "W2", "week_start": date(2025, 1, 8), "visits": 1000},
            ],
        )
    body = TestClient(create_app(lambda: engine, lambda: None)).get("/map").json()
    by_id = {w["warehouse_id"]: w for w in body["warehouses"]}
    w1, w2, w3 = by_id["W1"], by_id["W2"], by_id["W3"]
    assert (w1["weekly_visits"], w1["activity_rank"]) == (5000, 1)
    assert (w2["weekly_visits"], w2["activity_rank"]) == (1000, 2)
    # 3000 / 10000 * 1000 = 300; 2000 / 2000 * 1000 = 1000: the quiet site loses more per visit.
    assert (w1["loss_per_1000_visits"], w1["loss_rate_rank"]) == (300.0, 2)
    assert (w2["loss_per_1000_visits"], w2["loss_rate_rank"]) == (1000.0, 1)
    assert w3["weekly_visits"] is None and w3["activity_rank"] is None
    assert w3["loss_per_1000_visits"] is None and w3["loss_rate_rank"] is None


def test_the_map_still_works_before_the_site_activity_table_exists():
    """Without migration 0007 the site_activity table is missing: the map still answers, just
    without ranks, instead of failing."""
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    models = (Finding, RiskScore, Alert, Warehouse, RecentEvent)  # no SiteActivity
    Base.metadata.create_all(engine, tables=[m.__table__ for m in models])
    with engine.begin() as c:
        c.execute(insert(Warehouse), [{"warehouse_id": "W1", "name": "Hub", "city": "Memphis"}])
    response = TestClient(create_app(lambda: engine, lambda: None)).get("/map")
    assert response.status_code == 200
    (w1,) = response.json()["warehouses"]
    assert w1["activity_rank"] is None and w1["loss_per_1000_visits"] is None


def test_routes_follow_real_roads_between_the_warehouses(client):
    """T61: the fixture's W1 (Memphis) and W2 (Dallas) sit at the cities' coordinates, so the
    route between them carries the saved road path, starting at its own origin."""
    routes = {
        (r["from_warehouse_id"], r["to_warehouse_id"]): r
        for r in client.get("/map").json()["routes"]
    }
    there = routes[("W1", "W2")]
    assert there["road_km"] > 600  # Memphis to Dallas is about 700 km by road
    assert len(there["path"]) > 10
    assert abs(there["path"][0][0] - 35.1495) < 0.5  # starts in Memphis
    # W3 (Reno) -> W1 (Memphis) is also a saved road, the other way round.
    back = routes[("W3", "W1")]
    assert abs(back["path"][0][1] - (-119.8138)) < 0.5  # starts in Reno


def test_each_warehouse_has_its_city_crime_rate(client):
    """T63: the real FBI figures saved by T62, matched by city, with source and year."""
    saved = load_area_crime()
    w1 = next(w for w in client.get("/map").json()["warehouses"] if w["warehouse_id"] == "W1")
    crime = w1["area_crime"]
    memphis = saved["cities"]["Memphis"]
    assert crime["rate"] == memphis["rate"] and crime["ratio_to_us"] == memphis["ratio_to_us"]
    assert crime["year"] == saved["year"] and crime["us_rate"] == saved["us_rate"]
    assert crime["agency"] == "Memphis Police Department" and "FBI" in crime["source"]


def test_a_city_without_figures_gets_no_crime_rate_and_no_reading():
    """SC-28: no figures means nothing shown, never a guess."""
    warehouses = [
        {"warehouse_id": "W1", "city": "Nowhere", "loss_per_1000_visits": 50.0},
        {"warehouse_id": "W2", "city": None, "loss_per_1000_visits": 10.0},
    ]
    _add_area_crime(warehouses, load_area_crime())
    assert all(w["area_crime"] is None and w["area_reading"] is None for w in warehouses)


def test_the_reading_points_outside_or_inside_by_loss_and_area_crime():
    crime = {
        "year": 2025,
        "us_rate": 1000.0,
        "source": "FBI",
        "cities": {
            city: {"rate": ratio * 1000, "ratio_to_us": ratio, "agency": f"{city} PD"}
            for city, ratio in (("High", 3.0), ("Mid", 2.0), ("Low", 1.0), ("Low2", 0.9))
        },
    }
    warehouses = [
        {"warehouse_id": "W1", "city": "High", "loss_per_1000_visits": 900.0},  # lots, high crime
        {"warehouse_id": "W2", "city": "Low", "loss_per_1000_visits": 800.0},  # lots, low crime
        {"warehouse_id": "W3", "city": "Mid", "loss_per_1000_visits": 10.0},  # little lost
        {"warehouse_id": "W4", "city": "Low2", "loss_per_1000_visits": 20.0},  # little lost
        {"warehouse_id": "W5", "city": "High", "loss_per_1000_visits": None},  # no activity
    ]
    _add_area_crime(warehouses, crime)
    readings = [w["area_reading"] for w in warehouses]
    assert readings == ["outside", "inside", "low", "low", None]
    assert warehouses[4]["area_crime"]["ratio_to_us"] == 3.0  # the rate still shows


def test_one_site_alone_gets_no_reading():
    crime = {
        "year": 2025,
        "us_rate": 1.0,
        "source": "FBI",
        "cities": {"A": {"rate": 2.0, "ratio_to_us": 2.0, "agency": "A PD"}},
    }
    warehouses = [{"warehouse_id": "W1", "city": "A", "loss_per_1000_visits": 5.0}]
    _add_area_crime(warehouses, crime)
    assert warehouses[0]["area_reading"] is None


def test_the_map_and_the_summary_each_use_one_connection(client):
    """F3: Supabase is far away, so each new connection costs a health check. A page's queries
    share one connection: the map's nine queries and the summary's five each check out one."""
    from sqlalchemy import event

    engine = client.engine
    checkouts = []
    event.listen(engine, "checkout", lambda *args: checkouts.append(1))
    for path in ("/map", "/summary"):
        checkouts.clear()
        assert client.get(path).status_code == 200
        assert len(checkouts) == 1, path
