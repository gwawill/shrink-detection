"""Tests for the API endpoints (T17: FR-12), with a throwaway SQLite database and fake answers."""

from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert
from sqlalchemy.pool import StaticPool

from shrink.api.app import create_app
from shrink.db.models import Alert, Base, Finding, RiskScore
from shrink.rag.answer import Answer, Source


def finding(finding_id, level, pattern, value, **extra):
    """One findings row. Every column is present (empty where it does not apply), because a
    multi-row insert needs the same columns in every row."""
    row = {
        "finding_id": finding_id,
        "level": level,
        "pattern": pattern,
        "warehouse_id": "W3",
        "product_id": None,
        "employee_id": None,
        "dock_id": None,
        "to_warehouse_id": None,
        "rules": None,
        "first_date": date(2025, 3, 1),
        "last_date": date(2025, 5, 1),
        "events": 2,
        "units": 10,
        "value": value,
        "anomaly_score": None,
        "evidence": "evidence text",
    }
    row.update(extra)
    return row


@pytest.fixture
def engine():
    # One shared in-memory database for every connection the app opens.
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    tables = [Finding.__table__, RiskScore.__table__, Alert.__table__]
    Base.metadata.create_all(engine, tables=tables)
    with engine.begin() as connection:
        connection.execute(
            insert(Finding),
            [
                finding("F-W3-P009", "product", "expensive_products", 13000.0, product_id="P009"),
                finding(
                    "F-W5-P051", "product", "one_dock", 900.0, warehouse_id="W5", product_id="P051"
                ),
                finding("P-W3-expensive", "warehouse", "expensive_products", 97000.0, units=433),
                finding(
                    "P-W5-D2-receiving",
                    "dock",
                    "one_dock",
                    31000.0,
                    warehouse_id="W5",
                    dock_id="W5-D2",
                    units=479,
                ),
                finding(
                    "P-EMP010-writeoffs",
                    "employee",
                    "employee_writeoffs",
                    41000.0,
                    warehouse_id="W2",
                    employee_id="EMP010",
                    anomaly_score=0.85,
                    units=335,
                ),
            ],
        )
        connection.execute(
            insert(RiskScore),
            [
                {
                    "warehouse_id": "W3" if rank <= 15 else "W5",
                    "product_id": f"P{rank:03d}",
                    "snapshot_date": date(2025, 6, 29),
                    "risk_score": round(1 - rank / 100, 2),
                    "risk_rank": rank,
                    "model_name": "workspace.shrink_poc.shrink_risk_model",
                    "model_version": "4",
                    "scored_at": datetime(2026, 11, 8),
                }
                for rank in range(25, 0, -1)  # inserted out of order on purpose
            ],
        )
        connection.execute(
            insert(Alert),
            [
                {
                    "alert_id": i + 1,  # SQLite only auto-numbers INTEGER keys, not BIGINT
                    "event_id": f"EV{i}",
                    "event_time": datetime(2025, 6, 30, 5, 30),
                    "event_type": "counted",
                    "warehouse_id": "W3",
                    "product_id": "P009",
                    "quantity": 5,
                    "risk_score": 0.99,
                    "model_version": "4",
                    "created_at": datetime(2026, 11, 8, 10, i),
                }
                for i in range(3)
            ],
        )
    return engine


def fake_answerer(question):
    sources = [
        Source(1, "incident_note", "N001", "Night shift alone near the cage."),
        Source(2, "finding", "P-W3-expensive", "Expensive products short."),
    ]
    return Answer(question, "Likely night theft [1].", sources, [sources[0]])


@pytest.fixture
def client(engine):
    return TestClient(create_app(lambda: engine, lambda: fake_answerer))


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_findings_put_patterns_first_then_products_by_value(client):
    ids = [f["finding_id"] for f in client.get("/findings").json()]
    assert ids == [
        "P-W3-expensive",  # warehouse level
        "P-EMP010-writeoffs",  # employee level
        "P-W5-D2-receiving",  # dock level
        "F-W3-P009",  # products, biggest value first
        "F-W5-P051",
    ]


def test_findings_can_be_filtered(client):
    assert [f["finding_id"] for f in client.get("/findings?level=dock").json()] == [
        "P-W5-D2-receiving"
    ]
    assert len(client.get("/findings?pattern=one_dock").json()) == 2
    assert len(client.get("/findings?warehouse_id=W3&limit=1").json()) == 1


def test_one_finding_and_a_missing_one(client):
    body = client.get("/findings/P-EMP010-writeoffs").json()
    assert body["employee_id"] == "EMP010" and body["anomaly_score"] == 0.85
    assert client.get("/findings/nope").status_code == 404


def test_risk_scores_are_ranked_and_limited(client):
    body = client.get("/risk-scores").json()
    assert [r["risk_rank"] for r in body] == list(range(1, 21))
    assert [r["risk_rank"] for r in client.get("/risk-scores?warehouse_id=W5&limit=3").json()] == [
        16,
        17,
        18,
    ]


def test_alerts_newest_first(client):
    assert [a["event_id"] for a in client.get("/alerts").json()] == ["EV2", "EV1", "EV0"]


def test_summary(client):
    body = client.get("/summary").json()
    assert body["findings"] == 5
    assert body["alerts"] == 3
    assert [p["pattern"] for p in body["patterns"]] == [
        "expensive_products",
        "employee_writeoffs",
        "one_dock",
    ]
    assert body["patterns"][0]["units"] == 433
    assert [r["risk_rank"] for r in body["riskiest"]] == [1, 2, 3, 4, 5]


def test_ask_returns_the_answer_with_sources(client):
    body = client.post("/ask", json={"question": "Why is W3 losing stock?"}).json()
    assert body["answer"] == "Likely night theft [1]."
    assert body["cited"] == [1]
    assert [s["source_id"] for s in body["sources"]] == ["N001", "P-W3-expensive"]
    assert body["dont_know"] is False


def test_ask_rejects_an_empty_question(client):
    assert client.post("/ask", json={"question": ""}).status_code == 422


def test_docs_page_works(client):
    assert client.get("/docs").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    assert {"/findings", "/risk-scores", "/alerts", "/summary", "/ask"} <= set(paths)
