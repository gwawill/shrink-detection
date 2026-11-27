"""Tests for starting the explorer from the dashboard (T39), with the fakes from test_discover."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from test_discover import FakeRunner, backtest, engine  # noqa: F401  (engine is a fixture)

from shrink.agent.fake import FakeChat, call
from shrink.agent.manual import ManualDiscoveries, Started, TooManyRuns
from shrink.api.app import create_app
from shrink.db.models import AgentRun


def honest_empty_run():
    """Three theories tested, none held up: the shortest honest finish."""
    return FakeChat(
        [
            backtest("one"),
            backtest("two"),
            backtest("three"),
            call("submit_findings", rules=[], reason="nothing held up"),
        ]
    )


class Later:
    def __init__(self):
        self.jobs = []

    def __call__(self, job):
        self.jobs.append(job)

    def run_all(self):
        while self.jobs:
            self.jobs.pop(0)()


def starter(engine, background=None, per_day=2, chat_factory=honest_empty_run):  # noqa: F811
    return ManualDiscoveries(
        engine,
        chat_factory,
        FakeRunner,
        per_day=per_day,
        background=background or (lambda job: job()),
    )


def runs(engine):  # noqa: F811
    with Session(engine) as session:
        return session.scalars(select(AgentRun).order_by(AgentRun.run_id)).all()


def test_a_click_starts_a_discovery_run_in_the_background(engine):  # noqa: F811
    later = Later()
    started = starter(engine, background=later).start()
    assert started.outcome == "started"
    assert [(r.kind, r.trigger, r.status) for r in runs(engine)] == [
        ("discovery", "manual", "running")
    ]
    later.run_all()
    (run,) = runs(engine)
    assert (run.run_id, run.status) == (started.run_id, "finished")


def test_a_second_click_gets_the_run_already_going(engine):  # noqa: F811
    """SC-18: two clicks start one run."""
    later = Later()
    manual = starter(engine, background=later)
    first = manual.start()
    again = manual.start()
    assert (again.run_id, again.outcome) == (first.run_id, "running")
    assert len(later.jobs) == 1


def test_at_most_two_a_day(engine):  # noqa: F811
    manual = starter(engine)
    manual.start()
    manual.start()
    with pytest.raises(TooManyRuns, match="2 discovery runs"):
        manual.start()
    with engine.begin() as connection:  # a day later, the cap is free again
        connection.execute(
            update(AgentRun).values(started_at=datetime.now(UTC) - timedelta(hours=25))
        )
    assert manual.start().outcome == "started"


def test_a_run_stuck_for_over_30_minutes_is_ignored(engine):  # noqa: F811
    later = Later()
    manual = starter(engine, background=later)
    stuck = manual.start()
    with engine.begin() as connection:
        connection.execute(
            update(AgentRun).values(started_at=datetime.now(UTC) - timedelta(minutes=31))
        )
    assert manual.start().run_id != stuck.run_id


def test_a_crash_before_the_loop_closes_the_run_as_failed(engine):  # noqa: F811
    def no_model():
        raise RuntimeError("no Databricks login")

    started = starter(engine, chat_factory=no_model).start()
    (run,) = runs(engine)
    assert run.run_id == started.run_id
    assert run.status == "failed" and "no Databricks login" in run.error


# ---- the API route ------------------------------------------------------------------------


class FakeDiscoveries:
    def __init__(self, error=None):
        self.error = error

    def start(self):
        if self.error:
            raise self.error
        return Started(9, "running")


def client_with(engine, discoveries):  # noqa: F811
    return TestClient(create_app(lambda: engine, lambda: None, None, lambda: discoveries))


def test_the_route_returns_the_run(engine):  # noqa: F811
    response = client_with(engine, FakeDiscoveries()).post("/discoveries")
    assert response.status_code == 200
    assert response.json() == {"run_id": 9, "outcome": "running"}


def test_the_route_says_try_again_tomorrow_over_the_cap(engine):  # noqa: F811
    busy = client_with(engine, FakeDiscoveries(TooManyRuns("2 already")))
    response = busy.post("/discoveries")
    assert response.status_code == 429 and "try again tomorrow" in response.json()["detail"]


def test_without_a_starter_discovery_is_unavailable(engine):  # noqa: F811
    client = TestClient(create_app(lambda: engine, lambda: None))
    assert client.post("/discoveries").status_code == 503
