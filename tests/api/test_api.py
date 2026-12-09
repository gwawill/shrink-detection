"""Tests for the API endpoints (T17: FR-12), with a throwaway SQLite database and fake answers."""

from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert
from sqlalchemy.pool import StaticPool

from shrink.api.app import create_app
from shrink.db.models import (
    AgentRun,
    AgentStep,
    Alert,
    Base,
    CandidateCheck,
    Finding,
    Investigation,
    RiskScore,
)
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
    tables += [AgentRun.__table__, AgentStep.__table__, Investigation.__table__]
    tables += [CandidateCheck.__table__]
    Base.metadata.create_all(engine, tables=tables)
    with engine.begin() as connection:
        connection.execute(
            insert(Finding),
            [
                finding("F-W3-P009", "product", "many_small_losses", 13000.0, product_id="P009"),
                finding(
                    "F-W5-P051", "product", "one_dock", 900.0, warehouse_id="W5", product_id="P051"
                ),
                finding("P-W3-small-losses", "warehouse", "many_small_losses", 97000.0, units=433),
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
        add_agent_runs(connection)
    return engine


def add_agent_runs(connection):
    """Run 1 finished with a case file; run 2 is still going and has no case file yet."""
    connection.execute(
        insert(AgentRun),
        [
            {
                "run_id": 1,
                "kind": "investigation",
                "trigger": "batch",
                "subject_type": "risk_score",
                "subject_id": "W3:P009",
                "status": "finished",
                "stop_reason": "finished",
                "rounds": 3,
                "model_calls": 3,
                "tool_calls": 2,
                "started_at": datetime(2026, 11, 22, 9, 0),
                "finished_at": datetime(2026, 11, 22, 9, 1),
            },
            {
                "run_id": 2,
                "kind": "investigation",
                "trigger": "live",
                "subject_type": "alert",
                "subject_id": "3",
                "status": "running",
                "stop_reason": None,
                "rounds": 1,
                "model_calls": 1,
                "tool_calls": 1,
                "started_at": datetime(2026, 11, 22, 10, 0),
                "finished_at": None,
            },
        ],
    )
    step = {
        "kind": "tool_call",
        "tool_name": "stock_gaps",
        "arguments": {"warehouse_id": "W3", "product_id": "P009"},
        "reason": "see the gaps",
        "result_summary": "[step 1] 12 units missing over 30 days",
        "result_rows": 4,
        "created_at": datetime(2026, 11, 22, 9, 0, 10),
    }
    connection.execute(
        insert(AgentStep),
        [
            {**step, "step_id": 1, "run_id": 1, "agent": "investigator", "round": 1},
            {
                **step,
                "step_id": 2,
                "run_id": 1,
                "agent": "investigator",
                "round": 2,
                "kind": "result",
                "tool_name": "submit_case",
                "arguments": None,
            },
            {**step, "step_id": 3, "run_id": 2, "agent": "investigator", "round": 1},
            {**step, "step_id": 4, "run_id": 2, "agent": "investigator", "round": 1},
        ],
    )
    connection.execute(
        insert(Investigation),
        {
            "run_id": 1,
            "warehouse_id": "W3",
            "product_id": "P009",
            "likely_cause": "Expensive stock goes missing at night.",
            "pattern": "many_small_losses",
            "confidence": "medium",
            "confidence_reason": "Most losses are on the night shift.",
            "evidence": ["12 units missing [step 1]"],
            "next_action": "Recount P009 after the next night shift.",
        },
    )


def fake_answerer(question):
    sources = [
        Source(1, "incident_note", "N001", "Night shift alone near the cage."),
        Source(2, "finding", "P-W3-small-losses", "Expensive products short."),
    ]
    return Answer(question, "Likely night theft [1].", sources, [sources[0]])


@pytest.fixture
def client(engine):
    return TestClient(create_app(lambda: engine, lambda: fake_answerer))


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_cors_allows_local_dashboard_by_default(engine, monkeypatch):
    monkeypatch.delenv("DASHBOARD_ORIGINS", raising=False)
    client = TestClient(create_app(lambda: engine, lambda: fake_answerer))

    response = client.options(
        "/health",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )

    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_cors_allows_configured_dashboard_origins(engine, monkeypatch):
    monkeypatch.setenv(
        "DASHBOARD_ORIGINS", "https://shrink-ui.onrender.com, https://preview.example.com/"
    )
    client = TestClient(create_app(lambda: engine, lambda: fake_answerer))

    response = client.options(
        "/health",
        headers={
            "Origin": "https://shrink-ui.onrender.com",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.headers["access-control-allow-origin"] == "https://shrink-ui.onrender.com"


def test_findings_put_patterns_first_then_products_by_value(client):
    ids = [f["finding_id"] for f in client.get("/findings").json()]
    assert ids == [
        "P-W3-small-losses",  # warehouse level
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
        "many_small_losses",
        "employee_writeoffs",
        "one_dock",
    ]
    assert body["patterns"][0]["units"] == 433
    assert [r["risk_rank"] for r in body["riskiest"]] == [1, 2, 3, 4, 5]


def test_summary_for_one_warehouse(client):
    """G1: the overview's warehouse filter. Only W5's findings, alerts and risks count."""
    body = client.get("/summary", params={"warehouse_id": "W5"}).json()
    assert body["findings"] == 2
    assert [(p["pattern"], p["value"]) for p in body["patterns"]] == [("one_dock", 31000.0)]
    assert body["alerts"] == 0
    assert body["latest_alert_at"] is None
    assert [r["risk_rank"] for r in body["riskiest"]] == [16, 17, 18, 19, 20]


def test_a_transfer_route_counts_only_at_the_warehouse_it_leaves(engine, client):
    """G3b: stock sent from W2 to W5 arrived short. That loss is on the road, not in W5's
    counts, so only W2's summary counts it, as the overview's chart does."""
    with engine.begin() as connection:
        connection.execute(
            insert(Finding),
            [
                finding(
                    "P-W2-W5-route",
                    "route",
                    "transfers_arrive_short",
                    5000.0,
                    warehouse_id="W2",
                    to_warehouse_id="W5",
                )
            ],
        )
    w5 = client.get("/summary", params={"warehouse_id": "W5"}).json()
    assert "transfers_arrive_short" not in [p["pattern"] for p in w5["patterns"]]
    assert w5["findings"] == 2
    w2 = client.get("/summary", params={"warehouse_id": "W2"}).json()
    assert "transfers_arrive_short" in [p["pattern"] for p in w2["patterns"]]


def test_findings_for_one_warehouse_include_routes_arriving_there(engine, client):
    """G3: the Patterns page filtered to W5 lists the route from W2 that arrives at W5."""
    with engine.begin() as connection:
        connection.execute(
            insert(Finding),
            [
                finding(
                    "P-W2-W5-route",
                    "route",
                    "transfer_mismatch",
                    5000.0,
                    warehouse_id="W2",
                    to_warehouse_id="W5",
                )
            ],
        )
    ids = [f["finding_id"] for f in client.get("/findings?warehouse_id=W5").json()]
    assert ids == ["P-W2-W5-route", "P-W5-D2-receiving", "F-W5-P051"]
    w2 = [f["finding_id"] for f in client.get("/findings?warehouse_id=W2").json()]
    assert w2 == ["P-EMP010-writeoffs", "P-W2-W5-route"]


def test_alerts_for_one_warehouse(client):
    assert len(client.get("/alerts", params={"warehouse_id": "W3"}).json()) == 3
    assert client.get("/alerts", params={"warehouse_id": "W5"}).json() == []


def test_ask_returns_the_answer_with_sources(client):
    body = client.post("/ask", json={"question": "Why is W3 losing stock?"}).json()
    assert body["answer"] == "Likely night theft [1]."
    assert body["cited"] == [1]
    assert [s["source_id"] for s in body["sources"]] == ["N001", "P-W3-small-losses"]
    assert body["dont_know"] is False


def test_ask_rejects_an_empty_question(client):
    assert client.post("/ask", json={"question": ""}).status_code == 422


def test_docs_page_works(client):
    assert client.get("/docs").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    assert {"/findings", "/risk-scores", "/alerts", "/summary", "/ask", "/runs"} <= set(paths)


# ---- agents (T27) ---------------------------------------------------------------------------


def test_runs_newest_first_with_their_case_fields(client):
    body = client.get("/runs").json()
    assert [r["run_id"] for r in body] == [2, 1]
    running, finished = body
    assert running["status"] == "running" and running["pattern"] is None  # no case file yet
    assert (finished["pattern"], finished["confidence"], finished["product_id"]) == (
        "many_small_losses",
        "medium",
        "P009",
    )


def test_runs_can_be_filtered(client):
    assert [r["run_id"] for r in client.get("/runs?status=finished").json()] == [1]
    assert client.get("/runs?kind=discovery").json() == []


def test_one_run_with_its_case_and_steps(client):
    body = client.get("/runs/1").json()
    assert body["case"]["evidence"] == ["12 units missing [step 1]"]
    assert [s["step_id"] for s in body["steps"]] == [1, 2]
    assert body["steps"][0]["arguments"] == {"warehouse_id": "W3", "product_id": "P009"}
    running = client.get("/runs/2").json()
    assert running["case"] is None and len(running["steps"]) == 2
    assert client.get("/runs/99").status_code == 404


def test_steps_after_returns_only_newer_steps(client):
    assert [s["step_id"] for s in client.get("/runs/2/steps").json()] == [3, 4]
    assert [s["step_id"] for s in client.get("/runs/2/steps?after=3").json()] == [4]
    assert client.get("/runs/2/steps?after=4").json() == []


def test_a_discovery_run_includes_its_proposed_rules(client, engine):
    with engine.begin() as connection:
        connection.execute(
            insert(AgentRun),
            {
                "run_id": 3,
                "kind": "discovery",
                "trigger": "manual",
                "status": "finished",
                "rounds": 6,
                "model_calls": 6,
                "tool_calls": 5,
                "started_at": datetime(2026, 11, 23, 9, 0),
            },
        )
        connection.execute(
            insert(CandidateCheck),
            {
                "check_id": 1,
                "run_id": 3,
                "name": "returns without sales",
                "hypothesis": "Returns are recorded for products that were not sold.",
                "sql": "SELECT warehouse_id, product_id FROM silver_stock_events",
                "dev_precision": 0.9,
                "heldout_precision": 0.8,
            },
        )
    body = client.get("/runs/3").json()
    assert body["case"] is None
    assert [c["name"] for c in body["checks"]] == ["returns without sales"]
    assert body["checks"][0]["heldout_precision"] == 0.8
    assert client.get("/runs/1").json()["checks"] == []  # investigations have none


# ---- cases: the agents' results in one list -------------------------------------------------


def add_case(connection, run_id, subject_type, subject_id, warehouse_id, product_id, cause):
    connection.execute(
        insert(AgentRun),
        {
            "run_id": run_id,
            "kind": "investigation",
            "trigger": "batch",
            "subject_type": subject_type,
            "subject_id": subject_id,
            "status": "finished",
            "stop_reason": "finished",
            "started_at": datetime(2026, 11, 23, 9, run_id),
            "finished_at": datetime(2026, 11, 23, 9, run_id + 1),
        },
    )
    connection.execute(
        insert(Investigation),
        {
            "run_id": run_id,
            "warehouse_id": warehouse_id,
            "product_id": product_id,
            "likely_cause": cause,
            "pattern": "unknown",
            "confidence": "low",
            "next_action": "Recount it.",
        },
    )


def test_cases_show_the_newest_case_per_subject_with_its_risk(client, engine):
    with engine.begin() as connection:
        # W3:P009 is investigated again; a finding at W5 has no risk score.
        add_case(connection, 5, "risk_score", "W3:P009", "W3", "P009", "Newer view of P009.")
        add_case(connection, 6, "finding", "P-W5-D2-receiving", "W5", None, "Dock W5-D2.")
    body = client.get("/cases").json()
    assert [c["run_id"] for c in body] == [6, 5]  # newest first; run 2 has no case file
    finding_case, risk_case = body
    assert finding_case["risk_score"] is None
    assert risk_case["likely_cause"] == "Newer view of P009."  # not run 1's older case
    assert risk_case["runs"] == 2
    assert (risk_case["risk_rank"], risk_case["risk_score"]) == (9, 0.91)
    assert risk_case["next_action"] == "Recount it."


def test_cases_are_empty_before_any_agent_has_run(engine):
    with engine.begin() as connection:
        connection.execute(Investigation.__table__.delete())
    client = TestClient(create_app(lambda: engine, lambda: fake_answerer))
    assert client.get("/cases").json() == []


# ---- starting an investigation (T34) --------------------------------------------------------


class FakeInvestigations:
    """Answers like ManualInvestigations, and remembers what it was asked."""

    def __init__(self, error=None):
        self.error = error
        self.asked = []

    def start(self, subject_type, subject_id, recheck=False):
        from shrink.agent.manual import Started

        self.asked.append((subject_type, subject_id, recheck))
        if self.error:
            raise self.error
        return Started(7, "started")


def investigations_client(engine, fake):
    return TestClient(create_app(lambda: engine, lambda: fake_answerer, lambda: fake))


def test_starting_an_investigation(engine):
    fake = FakeInvestigations()
    client = investigations_client(engine, fake)
    body = {"subject_type": "risk_score", "subject_id": "W3:P009", "recheck": True}
    response = client.post("/investigations", json=body)
    assert response.status_code == 200
    assert response.json() == {"run_id": 7, "outcome": "started"}
    assert fake.asked == [("risk_score", "W3:P009", True)]


def test_starting_an_investigation_errors(engine):
    from shrink.agent.manual import TooManyRuns

    body = {"subject_type": "risk_score", "subject_id": "W3:P009"}
    unknown = investigations_client(engine, FakeInvestigations(LookupError("no such item")))
    assert unknown.post("/investigations", json=body).status_code == 404
    busy = investigations_client(engine, FakeInvestigations(TooManyRuns("5 already")))
    response = busy.post("/investigations", json=body)
    assert response.status_code == 429 and "try again later" in response.json()["detail"]
    bad_type = {"subject_type": "employee", "subject_id": "EMP010"}
    assert busy.post("/investigations", json=bad_type).status_code == 422


def test_without_a_starter_investigations_are_unavailable(client):
    body = {"subject_type": "risk_score", "subject_id": "W3:P009"}
    assert client.post("/investigations", json=body).status_code == 503


def test_names_by_id(engine):
    """T45: every product's and warehouse's name, by id; empty before the first publish."""
    from shrink.db.models import Product, Warehouse

    Base.metadata.create_all(engine, tables=[Product.__table__, Warehouse.__table__])
    client = TestClient(create_app(lambda: engine, lambda: fake_answerer))
    assert client.get("/names").json() == {"products": {}, "warehouses": {}}

    with engine.begin() as connection:
        connection.execute(
            insert(Product),
            [
                {
                    "product_id": "P153",
                    "name": "Acme Rocket 4",
                    "category": "running shoes",
                    "style_code": "AB1234-001",
                    "unit_price": 120.0,
                }
            ],
        )
        connection.execute(
            insert(Warehouse), [{"warehouse_id": "W3", "name": "Acme Hub 3", "city": "Town 3"}]
        )
    body = client.get("/names").json()
    assert body["products"] == {
        "P153": {"name": "Acme Rocket 4", "category": "running shoes", "style_code": "AB1234-001"}
    }
    assert body["warehouses"] == {"W3": {"name": "Acme Hub 3", "city": "Town 3"}}
