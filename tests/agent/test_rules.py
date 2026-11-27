"""Tests for adopting and retiring the explorer's rules (T40), with SQLite."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert
from sqlalchemy.pool import StaticPool
from test_discover import GOOD_RULE

from shrink.agent.rules import NotGoodEnough, WrongState, adopt, retire
from shrink.api.app import create_app
from shrink.db.models import AgentRun, AgentStep, Base, CandidateCheck, Investigation


@pytest.fixture
def engine():
    # One shared in-memory database, so the API's connections see the same rows.
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    tables = [AgentRun, AgentStep, CandidateCheck, Investigation]
    tables = [table.__table__ for table in tables]
    Base.metadata.create_all(engine, tables=tables)
    with engine.begin() as connection:
        connection.execute(
            insert(AgentRun),
            {
                "run_id": 1,
                "kind": "discovery",
                "trigger": "manual",
                "status": "finished",
                "started_at": datetime(2026, 11, 27, 9, 0),
            },
        )
        connection.execute(
            insert(CandidateCheck),
            [
                rule(1, "returns without sales", GOOD_RULE, 0.7),  # good enough
                rule(2, "weak", GOOD_RULE, 0.4),  # right only 4 times out of 10
                rule(3, "never scored", GOOD_RULE, None),
                rule(4, "unsafe", "DELETE FROM silver_stock_events", 0.9),
            ],
        )
    return engine


def rule(check_id, name, sql, heldout_precision):
    return {
        "check_id": check_id,
        "run_id": 1,
        "name": name,
        "hypothesis": "Returns are logged for products nobody bought.",
        "sql": sql,
        "heldout_precision": heldout_precision,
    }


def test_a_new_rule_starts_as_proposed(engine):
    with engine.connect() as connection:
        statuses = connection.execute(CandidateCheck.__table__.select()).mappings().all()
    assert {row["status"] for row in statuses} == {"proposed"}


def test_a_good_rule_is_adopted_then_retired_then_adopted_again(engine):
    adopted = adopt(engine, 1)
    assert adopted["status"] == "adopted" and adopted["decided_at"] is not None
    with pytest.raises(WrongState, match="already adopted"):
        adopt(engine, 1)
    assert retire(engine, 1)["status"] == "retired"
    assert adopt(engine, 1)["status"] == "adopted"  # a retired rule can come back


def test_weak_or_unscored_rules_cannot_be_adopted(engine):
    with pytest.raises(NotGoodEnough, match="right 4 times out of 10"):
        adopt(engine, 2)
    with pytest.raises(NotGoodEnough, match="not scored"):
        adopt(engine, 3)


def test_a_rule_that_fails_the_safety_check_cannot_be_adopted(engine):
    with pytest.raises(NotGoodEnough, match="safety check"):
        adopt(engine, 4)


def test_only_an_adopted_rule_can_be_retired(engine):
    with pytest.raises(WrongState, match="is proposed"):
        retire(engine, 1)


def test_an_unknown_rule(engine):
    with pytest.raises(LookupError):
        adopt(engine, 99)


# ---- the API routes -----------------------------------------------------------------------


def test_the_routes(engine):
    client = TestClient(create_app(lambda: engine, lambda: None))
    response = client.post("/checks/1/adopt")
    assert response.status_code == 200 and response.json()["status"] == "adopted"
    assert client.post("/checks/1/adopt").status_code == 409  # already adopted
    assert client.post("/checks/2/adopt").status_code == 422  # too weak
    weak = client.post("/checks/2/adopt").json()["detail"]
    assert "needs at least 5" in weak
    assert client.post("/checks/99/adopt").status_code == 404
    assert client.post("/checks/1/retire").json()["status"] == "retired"
    # The run page shows each rule's decision.
    assert client.get("/runs/1").json()["checks"][0]["status"] == "retired"
