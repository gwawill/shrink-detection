"""Tests for starting an investigation from the dashboard (T34), with SQLite and the fake model."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import create_engine, insert, select, update
from sqlalchemy.orm import Session

from shrink.agent.fake import FakeChat, call
from shrink.agent.manual import ManualInvestigations, TooManyRuns
from shrink.agent.watch import HourlyLimit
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

CASE = dict(
    likely_cause="Expensive stock goes missing on the night shift.",
    pattern="expensive_products",
    confidence="medium",
    confidence_reason="The findings point to night theft.",
    evidence=["W3 has a night-theft finding [step 1]"],
    next_action="Recount P153 after the next night shift.",
    reason="enough evidence",
)


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[t.__table__ for t in TABLES])
    with engine.begin() as connection:
        connection.execute(
            insert(RiskScore),
            [
                {
                    "warehouse_id": "W3",
                    "product_id": product,
                    "snapshot_date": date(2025, 6, 30),
                    "risk_score": 0.9,
                    "risk_rank": rank,
                    "model_name": "m",
                    "model_version": "1",
                    "scored_at": datetime(2026, 11, 7),
                }
                for rank, product in enumerate(["P153", "P154"], start=1)
            ],
        )
    return engine


def finishing_chat():
    return FakeChat(
        [
            call("list_findings", warehouse_id="W3", reason="see what detection found"),
            call("submit_case", **CASE),
        ]
    )


class Later:
    """A stand-in for the background thread: keeps each job until the test runs it."""

    def __init__(self):
        self.jobs = []

    def __call__(self, job):
        self.jobs.append(job)

    def run_all(self):
        while self.jobs:
            self.jobs.pop(0)()


def starter(engine, background=None, most=5, chat_factory=finishing_chat, mode="single"):
    return ManualInvestigations(
        engine,
        chat_factory,
        limit=HourlyLimit(most),
        background=background or (lambda job: job()),
        mode=mode,
    )


def runs(engine):
    with Session(engine) as session:
        return session.scalars(select(AgentRun).order_by(AgentRun.run_id)).all()


def test_a_new_item_starts_a_run_that_finishes_with_a_case(engine):
    started = starter(engine).start("risk_score", "W3:P153")
    assert started.outcome == "started"
    (run,) = runs(engine)
    assert (run.run_id, run.trigger, run.status, run.subject_id) == (
        started.run_id,
        "manual",
        "finished",
        "W3:P153",
    )
    with Session(engine) as session:
        case = session.get(Investigation, started.run_id)
    assert case.next_action == CASE["next_action"]


def test_the_run_number_comes_back_before_the_agent_works(engine):
    later = Later()
    started = starter(engine, background=later).start("risk_score", "W3:P153")
    assert [r.status for r in runs(engine)] == ["running"]  # created, not yet worked on
    later.run_all()
    assert [(r.run_id, r.status) for r in runs(engine)] == [(started.run_id, "finished")]


def test_a_second_click_while_running_gets_the_same_run(engine):
    """SC-17: two clicks, or two managers, start exactly one run."""
    later = Later()
    manual = starter(engine, background=later)
    first = manual.start("risk_score", "W3:P153")
    again = manual.start("risk_score", "W3:P153", recheck=True)  # even a re-check waits
    assert (again.run_id, again.outcome) == (first.run_id, "running")
    assert len(later.jobs) == 1 and len(runs(engine)) == 1


def test_a_recent_case_is_reused_unless_rechecked(engine):
    manual = starter(engine)
    first = manual.start("risk_score", "W3:P153")
    reused = manual.start("risk_score", "W3:P153")
    assert (reused.run_id, reused.outcome) == (first.run_id, "recent")
    fresh = manual.start("risk_score", "W3:P153", recheck=True)
    assert fresh.outcome == "started" and fresh.run_id != first.run_id


def test_a_case_older_than_7_days_is_not_reused(engine):
    manual = starter(engine)
    first = manual.start("risk_score", "W3:P153")
    with engine.begin() as connection:
        connection.execute(
            update(AgentRun).values(started_at=datetime.now(UTC) - timedelta(days=8))
        )
    assert manual.start("risk_score", "W3:P153").run_id != first.run_id


def test_a_run_stuck_as_running_for_long_is_ignored(engine):
    later = Later()
    manual = starter(engine, background=later)
    stuck = manual.start("risk_score", "W3:P153")  # never worked on: stays "running"
    with engine.begin() as connection:
        connection.execute(
            update(AgentRun).values(started_at=datetime.now(UTC) - timedelta(minutes=16))
        )
    assert manual.start("risk_score", "W3:P153").run_id != stuck.run_id


def test_the_hourly_cap_refuses_new_runs_but_still_shows_existing_ones(engine):
    manual = starter(engine, most=1)
    first = manual.start("risk_score", "W3:P153")
    with pytest.raises(TooManyRuns, match="1 investigations"):
        manual.start("risk_score", "W3:P154")
    assert manual.start("risk_score", "W3:P153").run_id == first.run_id  # costs nothing


def test_an_unknown_item_is_refused_before_any_run(engine):
    manual = starter(engine)
    with pytest.raises(LookupError):
        manual.start("risk_score", "W9:P999")
    with pytest.raises(ValueError):
        manual.start("alert", "not-a-number")
    assert runs(engine) == []


def test_a_crash_before_the_loop_closes_the_run_as_failed(engine):
    def no_model():
        raise RuntimeError("no Databricks login")

    started = starter(engine, chat_factory=no_model).start("risk_score", "W3:P153")
    (run,) = runs(engine)
    assert run.run_id == started.run_id
    assert run.status == "failed" and "no Databricks login" in run.error


# ---- the team behind the button (T38) -------------------------------------------------------


def team_chat():
    """The fake model plays each team member in turn: coordinator, one specialist, critic."""
    return FakeChat(
        [
            call("ask_specialists", specialists=["theft"], reason="night losses?"),
            call("list_findings", warehouse_id="W3", reason="see what detection found"),
            call(
                "submit_brief",
                verdict="fits",
                claim="This fits my pattern.",
                evidence=["W3 findings [step 1]"],
                confidence="medium",
                reason="done",
            ),
            call("submit_review", objections=[], reason="checked"),
            call("submit_case", **CASE, objections_answered="none raised"),
        ]
    )


def test_the_button_can_run_the_team(engine):
    later = Later()
    manual = starter(engine, background=later, chat_factory=team_chat, mode="team")
    started = manual.start("risk_score", "W3:P153")
    # The run row is made up front with the team's kind, and the team fills in that same row.
    assert [(r.kind, r.status) for r in runs(engine)] == [("team_investigation", "running")]
    later.run_all()
    (run,) = runs(engine)
    assert (run.run_id, run.kind, run.status) == (started.run_id, "team_investigation", "finished")
    with Session(engine) as session:
        steps = session.scalars(select(AgentStep.agent).where(AgentStep.run_id == run.run_id))
        agents = set(steps)
    assert agents == {"coordinator", "theft", "critic"}
    assert manual.start("risk_score", "W3:P153").outcome == "recent"  # the team's case is reused


def test_a_slow_team_run_is_not_mistaken_for_a_stuck_one(engine):
    later = Later()
    manual = starter(engine, background=later, chat_factory=team_chat, mode="team")
    first = manual.start("risk_score", "W3:P153")
    with engine.begin() as connection:  # 12 minutes in: slow, but within the team's 10 + margin
        connection.execute(
            update(AgentRun).values(started_at=datetime.now(UTC) - timedelta(minutes=12))
        )
    assert manual.start("risk_score", "W3:P153").run_id == first.run_id
