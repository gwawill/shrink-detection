"""Tests for the marking script's logic (T32), on small made-up answer keys and runs."""

from datetime import datetime, timedelta

import pandas as pd
import pytest
from sqlalchemy import create_engine, insert

from shrink.agent.check_agents import (
    Mark,
    Subject,
    choose_subjects,
    debate_counts,
    limit_breaches,
)
from shrink.db.models import AgentRun, AgentStep, Base

KEY = {
    "scenarios": [
        {
            "scenario_id": "S1",
            "type": "night_theft",
            "warehouse_id": "W3",
            "incidents": [{"product_id": "P009", "units": 1}, {"product_id": "P057", "units": 4}],
        },
        {
            "scenario_id": "S2",
            "type": "fraudulent_adjustments",
            "warehouse_id": "W2",
            "incidents": [{"product_id": "P100", "units": 2}],
        },
        {
            "scenario_id": "S3",
            "type": "transfer_leakage",
            "from_warehouse_id": "W1",
            "to_warehouse_id": "W4",
            "incidents": [{"product_id": "P120", "units_sent": 10, "units_received": 7}],
        },
        {
            "scenario_id": "S4",
            "type": "receiving_errors",
            "warehouse_id": "W5",
            "incidents": [{"product_id": "P051", "units_recorded": 50, "units_arrived": 44}],
        },
    ]
}
HIDDEN = {"scenarios": [{"warehouse_id": "W4", "incidents": [{"product_id": "P016", "units": 2}]}]}
POOL = pd.DataFrame(
    [
        ("W3", "P057"),
        ("W1", "P001"),
        ("W2", "P002"),
        ("W4", "P016"),  # touched by the secret scenario: never a quiet product
        ("W1", "P120"),  # touched by S3: never a quiet product
        ("W5", "P003"),
    ],
    columns=["warehouse_id", "product_id"],
)


def test_subjects_are_the_biggest_loss_per_scenario_then_three_quiet_ones():
    subjects = choose_subjects(KEY, HIDDEN, POOL)
    assert [(s.id, s.expected) for s in subjects] == [
        ("W3:P057", "expensive_products"),  # 4 units beats P009's 1
        ("W2:P100", "employee_writeoffs"),
        ("W1:P120", "transfer_mismatch"),
        ("W5:P051", "one_dock"),
        # The least risky untouched pairs, in risk order.
        ("W1:P001", "unknown"),
        ("W2:P002", "unknown"),
        ("W5:P003", "unknown"),
    ]


@pytest.mark.parametrize(
    "expected, pattern, confidence, right, confidently_wrong",
    [
        ("one_dock", "one_dock", "high", True, False),
        ("one_dock", "expensive_products", "high", False, True),
        ("one_dock", "expensive_products", "medium", False, False),
        ("one_dock", None, None, False, False),  # no case file: wrong, but not confident
        ("unknown", "unknown", "medium", True, False),
        ("unknown", "one_dock", "low", True, False),  # honest: low confidence
        ("unknown", "one_dock", "high", False, True),
    ],
)
def test_what_counts_as_right(expected, pattern, confidence, right, confidently_wrong):
    subject = Subject("x", "W1", "P001", expected)
    mark = Mark(1, "finished", pattern, confidence, 5)
    assert mark.right(subject) is right
    assert mark.confidently_wrong(subject) is confidently_wrong


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[AgentRun.__table__, AgentStep.__table__])
    return engine


def run_row(run_id, kind, rounds=3, tools=3, calls=3, seconds=30):
    start = datetime(2026, 11, 23, 9, 0)
    return {
        "run_id": run_id,
        "kind": kind,
        "trigger": "check",
        "status": "finished",
        "rounds": rounds,
        "tool_calls": tools,
        "model_calls": calls,
        "started_at": start,
        "finished_at": start + timedelta(seconds=seconds),
    }


def test_limit_breaches(engine):
    with engine.begin() as connection:
        connection.execute(
            insert(AgentRun),
            [
                run_row(1, "investigation"),
                run_row(2, "investigation", calls=11),  # over 10
                run_row(3, "team_investigation", calls=40, seconds=650),  # 10 min + slack: ok
                run_row(4, "discovery", seconds=1300),  # over 20 min + slack
            ],
        )
    breaches = limit_breaches(engine)
    assert len(breaches) == 2
    assert "run 2 (investigation): model calls 11 > 10" in breaches
    assert breaches[1].startswith("run 4 (discovery): seconds")


def test_debate_counts(engine):
    def step(run_id, kind, tool, arguments):
        return {
            "run_id": run_id,
            "agent": "x",
            "round": 1,
            "kind": kind,
            "tool_name": tool,
            "arguments": arguments,
        }

    objections = {"objections": [{"specialist": "theft", "objection": "a"}] * 3}
    with engine.begin() as connection:
        connection.execute(insert(AgentRun), [run_row(1, "team_investigation")])
        connection.execute(
            insert(AgentStep),
            [
                step(1, "result", "submit_review", objections),
                step(1, "tool_call", "send_objection", {"number": 1}),
                step(1, "error", "send_objection", {"number": 1}),  # refused: not a reply
                step(1, "tool_call", "send_objection", {"number": 3}),
            ],
        )
    assert debate_counts(engine, [1]) == (3, 2, 0)  # objection 2 was never sent back
