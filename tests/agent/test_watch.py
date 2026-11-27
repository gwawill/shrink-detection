"""Tests for the live trigger and the new alert columns (T26), with SQLite and the fake model."""

from datetime import datetime

import pytest
from sqlalchemy import create_engine, insert, select

from shrink.agent.fake import FakeChat, call
from shrink.agent.watch import HourlyLimit, Watcher
from shrink.db.models import (
    AgentRun,
    AgentStep,
    Alert,
    Base,
    Finding,
    Investigation,
    RecentEvent,
    RecentPosition,
    RiskScore,
)
from shrink.streaming.live_scoring import ScoredEvent, alert_row

TABLES = [
    Finding,
    RiskScore,
    Alert,
    RecentPosition,
    RecentEvent,
    AgentRun,
    AgentStep,
    Investigation,
]


def scored(event_id="L1"):
    event = {
        "event_id": event_id,
        "event_time": datetime(2026, 11, 22, 2, 15),
        "event_type": "counted",
        "warehouse_id": "W3",
        "product_id": "P153",
        "quantity": 38,
        "employee_id": "EMP007",
        "shift": "night",
        "dock_id": None,
    }
    return ScoredEvent(event, risk_score=0.91, gap=3, alert=True, latency_seconds=0.2)


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[t.__table__ for t in TABLES])
    return engine


def add_alerts(engine, *event_ids):
    with engine.begin() as connection:
        connection.execute(insert(Alert), [alert_row(scored(e), "3") for e in event_ids])


def finishing_replies(n):
    replies = []
    for _ in range(n):
        replies += [
            call("stock_gaps", warehouse_id="W3", product_id="P153", reason="gaps"),
            call(
                "submit_case",
                likely_cause="Night theft.",
                pattern="expensive_products",
                confidence="low",
                confidence_reason="Only one count so far.",
                evidence=["no recent positions [step 1]"],
                next_action="Recount P153 tomorrow night.",
                reason="done",
            ),
        ]
    return replies


def test_alert_row_keeps_employee_shift_and_dock():
    row = alert_row(scored(), "3")
    assert (row["employee_id"], row["shift"], row["dock_id"]) == ("EMP007", "night", None)
    assert row["risk_score"] == 0.91 and row["model_version"] == "3"


def test_hourly_limit_is_a_sliding_window():
    now = [0.0]
    limit = HourlyLimit(most=2, clock=lambda: now[0])
    assert limit.allow() and limit.allow()
    assert not limit.allow()  # third in the same hour
    now[0] = 3599
    assert not limit.allow()
    now[0] = 3600  # the first start is now an hour old
    assert limit.allow()


def test_only_alerts_after_start_are_investigated(engine):
    add_alerts(engine, "OLD")
    watcher = Watcher(engine, FakeChat(finishing_replies(2)), log=lambda _: None, mode="single")
    assert watcher.check_once() == []  # the old alert is left alone
    add_alerts(engine, "NEW1", "NEW2")
    assert [status for _, status in watcher.check_once()] == ["finished", "finished"]
    assert watcher.check_once() == []  # nothing is investigated twice
    with engine.connect() as connection:
        runs = connection.execute(select(AgentRun.trigger, AgentRun.subject_type)).all()
    assert runs == [("live", "alert"), ("live", "alert")]


def test_alerts_beyond_the_hourly_limit_are_skipped(engine):
    watcher = Watcher(
        engine,
        FakeChat(finishing_replies(2)),
        limit=HourlyLimit(most=2),
        log=lambda _: None,
        mode="single",
    )
    add_alerts(engine, "A", "B", "C")
    assert [status for _, status in watcher.check_once()] == ["finished", "finished", "skipped"]


def test_the_task_includes_the_new_alert_columns(engine):
    chat = FakeChat(finishing_replies(1))
    watcher = Watcher(engine, chat, log=lambda _: None, mode="single")
    add_alerts(engine, "L1")
    watcher.check_once()
    task = chat.sent[0]["messages"][1]["content"]
    assert "employee_id=EMP007" in task and "shift=night" in task


def test_the_embedder_is_loaded_once_up_front(engine):
    made = []
    Watcher(engine, FakeChat([]), embedder_factory=lambda: made.append(1) or "model", mode="single")
    assert made == [1]
