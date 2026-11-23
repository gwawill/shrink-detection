"""Tests for the discovery agent (T31), with a fake warehouse, the fake model and SQLite."""

from datetime import timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from shrink.agent.discover import MAX_BACKTESTS, Explorer, check_rule, discover
from shrink.agent.fake import FakeChat, call, calls
from shrink.db.models import AgentRun, AgentStep, Base, CandidateCheck

# Gaps (as Databricks returns them: text) over Jan to Jun. W4 P016/P035 are the unexplained
# losses; W3 P009 is explained by an existing rule.
POSITIONS = [
    ["W4", "P016", "2025-02-10", "4", "600.0"],  # development period
    ["W4", "P035", "2025-03-10", "3", "450.0"],  # development period
    ["W4", "P016", "2025-05-20", "5", "750.0"],  # held-out period
    ["W3", "P009", "2025-03-01", "6", "1500.0"],
    ["W1", "P100", "2025-06-29", "0", "0.0"],  # sets the last day
    ["W1", "P100", "2025-01-01", "0", "0.0"],  # sets the first day
]
FINDINGS = [
    ["product", "unexplained", "W4", "P016", "1350.0"],
    ["product", "unexplained", "W4", "P035", "450.0"],
    ["product", "expensive_products", "W3", "P009", "1500.0"],
    ["warehouse", "expensive_products", "W3", None, "1500.0"],
]
GOOD_RULE = (
    "SELECT warehouse_id, product_id FROM silver_stock_events "
    "WHERE event_time >= :start_date AND event_time < :end_date AND event_type = 'returned' "
    "GROUP BY warehouse_id, product_id HAVING COUNT(*) > 3"
)


class FakeRunner:
    """Answers the explorer's own queries with POSITIONS and FINDINGS, and any rule with the
    flags given. Records the date parameters each rule ran with."""

    def __init__(self, flags=(("W4", "P016"), ("W4", "P035"))):
        self.flag_rows = [list(pair) for pair in flags]
        self.rule_runs = []

    def query(self, sql, row_limit=50, parameters=None):
        if "FROM gold_daily_position WHERE gap_units IS NOT NULL" in sql:
            return ["warehouse_id", "product_id", "date", "gap_units", "gap_value"], POSITIONS, 6
        if "FROM gold_shrink_findings" in sql:
            return ["level", "pattern", "warehouse_id", "product_id", "value"], FINDINGS, 4
        self.rule_runs.append(parameters)
        return ["warehouse_id", "product_id"], self.flag_rows, len(self.flag_rows)

    def tools(self):
        return []


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    tables = [AgentRun.__table__, AgentStep.__table__, CandidateCheck.__table__]
    Base.metadata.create_all(engine, tables=tables)
    return engine


# ---- what counts as a rule --------------------------------------------------------------


def test_a_good_rule_passes():
    assert ":start_date" in check_rule(GOOD_RULE)


@pytest.mark.parametrize(
    "rule, reason",
    [
        (
            "SELECT warehouse_id, product_id FROM silver_stock_events "
            "WHERE event_time >= :start_date",
            ":end_date",
        ),
        ("SELECT warehouse_id, product_id FROM gold_shrink_findings", ":start_date"),
        (GOOD_RULE.replace("event_type = 'returned'", "product_id = 'P016'"), "must not name ids"),
        (GOOD_RULE.replace("event_type = 'returned'", "employee_id = 'EMP025'"), "ids"),
        (GOOD_RULE.replace("event_type = 'returned'", "warehouse_id = 'W4'"), "ids"),
        ("DROP TABLE gold_risk_scores", "only SELECT"),
        # Reading the outcome it is scored against would be cheating, not discovery.
        (
            "SELECT warehouse_id, product_id FROM gold_shrink_findings WHERE pattern = "
            "'unexplained' AND last_date >= :start_date AND last_date < :end_date",
            "may not read gold_shrink_findings",
        ),
        (
            "SELECT warehouse_id, product_id FROM gold_daily_position "
            "WHERE date >= :start_date AND date < :end_date AND gap_units > 3",
            "may not read gold_daily_position",
        ),
    ],
)
def test_bad_rules_are_refused(rule, reason):
    with pytest.raises(ValueError, match=reason):
        check_rule(rule)


# ---- the explorer's tools ----------------------------------------------------------------


def test_history_and_periods_load():
    explorer = Explorer(FakeRunner())
    explorer.load_history()
    assert explorer.known == {("W3", "P009")}
    assert str(explorer.development.start) == "2025-01-01"
    assert str(explorer.held_out.end) == "2025-06-29"
    assert "W4: 2 unexplained product finding(s)" in explorer.task()


def test_backtest_scores_the_development_period_only():
    runner = FakeRunner()
    explorer = Explorer(runner)
    explorer.load_history()
    output = explorer.backtest_check("returns", "Fake returns at one warehouse.", GOOD_RULE)
    assert "precision 100%" in output.text
    assert "overlap with existing rules 0%" in output.text
    assert runner.rule_runs[0]["start_date"] == "2025-01-01"
    # The rule reads "before :end_date", so it gets the day after the period's last day.
    day_after = explorer.development.end + timedelta(days=1)
    assert runner.rule_runs[0]["end_date"] == day_after.isoformat()


def test_backtests_are_capped():
    explorer = Explorer(FakeRunner())
    explorer.load_history()
    explorer.backtests = MAX_BACKTESTS
    with pytest.raises(ValueError, match="used all"):
        explorer.backtest_check("x", "y", GOOD_RULE)


def test_a_rule_must_return_the_place_columns():
    runner = FakeRunner()
    explorer = Explorer(runner)
    explorer.load_history()
    runner.query = lambda sql, row_limit=50, parameters=None: (
        (["warehouse_id", "product_id", "date", "gap_units", "gap_value"], POSITIONS, 6)
        if "gap_units IS NOT NULL" in sql
        else (["employee_id"], [["EMP025"]], 1)
    )
    with pytest.raises(ValueError, match="warehouse_id and product_id"):
        explorer.score(GOOD_RULE, explorer.development)


# ---- a whole discovery run ---------------------------------------------------------------


def test_a_discovery_run_saves_rules_with_both_scores(engine):
    runner = FakeRunner()
    chat = FakeChat(
        [
            # `calls` because the tool has a value called "name", like call()'s first argument.
            calls(
                (
                    "backtest_check",
                    {
                        "name": "returns",
                        "hypothesis": "Fake returns.",
                        "rule_sql": GOOD_RULE,
                        "reason": "test the theory",
                    },
                )
            ),
            call(
                "submit_findings",
                rules=[{"name": "returns", "hypothesis": "Fake returns.", "sql": GOOD_RULE}],
                reason="it holds up",
            ),
        ]
    )
    run_id, result = discover(engine, chat, runner)
    assert result.status == "finished"
    with Session(engine) as session:
        run = session.get(AgentRun, run_id)
        check = session.scalars(select(CandidateCheck)).one()
        agents = set(session.scalars(select(AgentStep.agent)))
    assert run.kind == "discovery" and run.subject_type is None
    assert agents == {"explorer"}
    assert check.name == "returns" and check.sql == GOOD_RULE
    assert check.dev_precision == 1.0 and check.dev_overlap == 0.0
    assert check.heldout_precision == 0.5  # P035 had no gap in the held-out period
    # The rule ran on the development period (backtest + final score), then held-out once.
    assert [p["start_date"] for p in runner.rule_runs] == ["2025-01-01", "2025-01-01", "2025-05-01"]


def backtest(theory):
    # `calls` because the tool has a value called "name", like call()'s first argument.
    return calls(
        (
            "backtest_check",
            {"name": theory, "hypothesis": theory, "rule_sql": GOOD_RULE, "reason": "test"},
        )
    )


def test_an_empty_submission_after_three_theories_is_an_honest_finish(engine):
    chat = FakeChat(
        [
            backtest("one"),
            backtest("two"),
            backtest("three"),
            call("submit_findings", rules=[], reason="nothing held up"),
        ]
    )
    _, result = discover(engine, chat, FakeRunner())
    assert result.status == "finished"
    with Session(engine) as session:
        assert session.scalars(select(CandidateCheck)).all() == []


def test_giving_up_before_three_theories_is_refused(engine):
    chat = FakeChat(
        [
            backtest("one"),
            call("submit_findings", rules=[], reason="giving up"),
            backtest("two"),
            backtest("three"),
            call("submit_findings", rules=[], reason="now really nothing"),
        ]
    )
    _, result = discover(engine, chat, FakeRunner())
    assert result.status == "finished"
    assert "test at least 3" in chat.sent[2]["messages"][-1]["content"]


def test_a_submitted_rule_that_names_ids_is_sent_back(engine):
    bad = GOOD_RULE.replace("event_type = 'returned'", "product_id = 'P016'")
    chat = FakeChat(
        [
            call(
                "submit_findings",
                rules=[{"name": "x", "hypothesis": "y", "sql": bad}],
                reason="done",
            ),
            call(
                "submit_findings",
                rules=[{"name": "x", "hypothesis": "y", "sql": GOOD_RULE}],
                reason="fixed",
            ),
        ]
    )
    _, result = discover(engine, chat, FakeRunner())
    assert result.status == "finished"
    assert "must not name ids" in chat.sent[1]["messages"][-1]["content"]
