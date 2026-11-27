"""Tests for the investigator's tools, saving, investigate() and the batch (T25).

They use an in-memory SQLite database with a few made-up rows, and the fake model, so they need
no Supabase and no Databricks.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import create_engine, insert, select, update
from sqlalchemy.orm import Session

from shrink.agent.batch import candidates, run_batch, select_subjects
from shrink.agent.fake import FakeChat, call
from shrink.agent.investigate import investigate
from shrink.agent.store import RunStore, Subject
from shrink.agent.tools import MAX_ROWS, InvestigatorTools, check_days, check_id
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
NEWEST = date(2025, 6, 30)


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[t.__table__ for t in TABLES])
    with engine.begin() as connection:
        connection.execute(
            insert(Finding),
            [
                finding(
                    "P-EMP010-writeoffs",
                    "employee",
                    "employee_writeoffs",
                    "W2",
                    900.0,
                    employee_id="EMP010",
                ),
                finding(
                    "P-W1-W4-transfers",
                    "route",
                    "transfer_mismatch",
                    "W1",
                    700.0,
                    to_warehouse_id="W4",
                ),
                finding(
                    "G-W3-P153", "product", "expensive_products", "W3", 500.0, product_id="P153"
                ),
            ]
            + [
                finding(
                    f"G-W5-P{i:03d}", "product", "one_dock", "W5", 10.0 + i, product_id=f"P{i:03d}"
                )
                for i in range(30)
            ],
        )
        connection.execute(
            insert(RiskScore),
            [
                {
                    "warehouse_id": "W3",
                    "product_id": f"P{i:03d}",
                    "snapshot_date": NEWEST,
                    "risk_score": 0.9 - i / 100,
                    "risk_rank": i + 1,
                    "model_name": "m",
                    "model_version": "1",
                    "scored_at": datetime(2026, 11, 7),
                }
                for i in range(8)
            ],
        )
        connection.execute(
            insert(RecentPosition),
            [
                position(
                    NEWEST - timedelta(days=d),
                    counted=40 if d % 7 == 0 else None,
                    gap=3 if d % 7 == 0 else None,
                    adjusted=-1 if d == 3 else 0,
                )
                for d in range(40)  # 40 days, so the 30-day window really cuts some off
            ],
        )
        connection.execute(
            insert(RecentEvent),
            [
                event(i, "night" if i < 8 else "day", "EMP001" if i % 2 else "EMP002")
                for i in range(10)
            ]
            + [event(99, "night", "EMP001", event_type="counted", quantity=250, days_ago=1)],
        )
    return engine


def finding(finding_id, level, pattern, warehouse, value, **extra):
    row = {
        "finding_id": finding_id,
        "level": level,
        "pattern": pattern,
        "warehouse_id": warehouse,
        "product_id": None,
        "employee_id": None,
        "dock_id": None,
        "to_warehouse_id": None,
        "units": 10,
        "value": value,
        "evidence": f"{pattern} evidence",
    }
    return {**row, **extra}


def position(day, counted=None, gap=None, adjusted=0):
    return {
        "warehouse_id": "W3",
        "product_id": "P153",
        "date": day,
        "received": 5,
        "shipped": 2,
        "transferred_in": 0,
        "transferred_out": 0,
        "sold": 1,
        "returned": 0,
        "adjusted": adjusted,
        "counted": counted,
        "gap_units": gap,
        "gap_value": gap * 240.0 if gap else None,
        "expected_end_of_day": 40,
    }


def event(i, shift, employee, event_type="received", quantity=4, days_ago=None):
    return {
        "event_id": f"E{i}",
        "event_time": datetime(2025, 6, 30, 3)
        - timedelta(days=i if days_ago is None else days_ago),
        "event_type": event_type,
        "warehouse_id": "W3",
        "product_id": "P153",
        "quantity": quantity,
        "unit_price": 240.0,
        "employee_id": employee,
        "shift": shift,
        "dock_id": "W3-D1",
    }


# ---- value checks: bad values are refused before any query runs ----------------------------


@pytest.mark.parametrize(
    "call_tool",
    [
        lambda t: t.stock_gaps("W3; DROP TABLE findings", "P153"),
        lambda t: t.stock_gaps("W3", "153"),
        lambda t: t.stock_gaps("W3", "P153", days=31),
        lambda t: t.stock_gaps("W3", "P153", days="lots"),
        lambda t: t.event_breakdown("W3", group_by="password"),
        lambda t: t.event_breakdown("W3", group_by="shift", event_type="sold"),
        lambda t: t.list_findings(pattern="anything"),
        lambda t: t.list_findings(employee_id="bob"),
        lambda t: t.search_notes("x"),
    ],
)
def test_bad_values_are_refused_before_any_query(call_tool):
    tools = InvestigatorTools(engine=None)  # any query would crash on None, not raise ValueError
    with pytest.raises(ValueError):
        call_tool(tools)


def test_ids_are_tidied_before_checking():
    assert check_id("warehouse_id", " w3 ") == "W3"
    assert check_id("dock_id", "w5-d2") == "W5-D2"
    assert check_days("7") == 7


# ---- the tools against data ----------------------------------------------------------------


def test_list_findings_filters_and_caps_rows(engine):
    tools = InvestigatorTools(engine)
    all_w5 = tools.list_findings(warehouse_id="W5")
    assert all_w5.rows == MAX_ROWS
    assert "(showing the first 20 of 30)" in all_w5.text
    # A route finding is found from either end.
    assert "P-W1-W4-transfers" in tools.list_findings(warehouse_id="W4").text
    writeoffs = tools.list_findings(employee_id="emp010")
    assert writeoffs.rows == 1 and "employee_writeoffs" in writeoffs.text


def test_risk_scores_say_out_of_how_many(engine):
    output = InvestigatorTools(engine).get_risk_scores(product_id="P002")
    assert "out of 8" in output.text
    assert "risk_rank=3" in output.text


def test_stock_gaps_uses_only_the_window(engine):
    output = InvestigatorTools(engine).stock_gaps("W3", "P153", days=30)
    # Counts on days 0, 7, 14, 21, 28 fall inside 30 days (35 does not): 5 counts x 3 units.
    assert "gap_units=15" in output.text
    assert "count_days=5" in output.text
    assert output.summary == "15 units missing over 30 days"


def test_event_breakdown_groups_and_never_adds_counts(engine):
    output = InvestigatorTools(engine).event_breakdown("W3", group_by="shift", days=30)
    lines = output.text.splitlines()
    night = next(line for line in lines if "shift=night" in line and "received" in line)
    assert "events=8" in night and "units=32" in night and "share=73%" in night
    counted = next(line for line in lines if "counted" in line)
    assert "units" not in counted  # 250 counted units are stock on the shelf, not a movement


def test_results_are_numbered_and_the_case_must_cite_real_steps(engine):
    tools = InvestigatorTools(engine)
    by_name = {tool.name: tool for tool in tools.tools(search=False)}
    first = by_name["stock_gaps"].run(warehouse_id="W3", product_id="P153")
    assert first.text.startswith("[step 1] ")
    good = dict(
        likely_cause="Night theft.",
        pattern="expensive_products",
        confidence="medium",
        confidence_reason="Clear night pattern.",
        evidence=["15 units missing [step 1]"],
        next_action="Recount at night.",
    )
    tools.check_case(**good)
    with pytest.raises(ValueError, match="do not exist"):
        tools.check_case(**{**good, "evidence": ["made up [step 4]"]})
    with pytest.raises(ValueError, match="cites no step"):
        tools.check_case(**{**good, "evidence": ["trust me"]})
    with pytest.raises(ValueError):
        tools.check_case(**{**good, "pattern": "aliens"})


# ---- investigate(): the whole thing, with the fake model -----------------------------------


CASE = dict(
    likely_cause="Expensive stock goes missing on the night shift.",
    pattern="expensive_products",
    confidence="medium",
    confidence_reason="Most events are at night.",
    evidence=["73% of receipts are on the night shift [step 1]"],
    next_action="Recount P153 after the next night shift.",
    reason="enough evidence",
)


def test_investigate_saves_run_steps_and_case(engine):
    chat = FakeChat(
        [
            call("event_breakdown", warehouse_id="W3", group_by="shift", reason="night?"),
            call("submit_case", **CASE),
        ]
    )
    run_id, result = investigate(engine, "risk_score", "W3:P000", chat, trigger="batch")
    assert result.status == "finished"
    # The task the model got already contains the subject's row.
    assert "risk_rank" in chat.sent[0]["messages"][1]["content"]
    # A Session reads rows back as model objects (run.status rather than row[5]).
    with Session(engine) as session:
        run = session.scalars(select(AgentRun)).one()
        steps = session.scalars(select(AgentStep).order_by(AgentStep.step_id)).all()
        case = session.scalars(select(Investigation)).one()
    assert (run.run_id, run.status, run.trigger, run.subject_id) == (
        run_id,
        "finished",
        "batch",
        "W3:P000",
    )
    assert run.finished_at is not None and run.tool_calls == 1
    assert [s.kind for s in steps] == ["tool_call", "result"]
    assert steps[0].reason == "night?" and steps[0].result_summary.startswith("[step 1]")
    assert (case.warehouse_id, case.product_id, case.pattern) == (
        "W3",
        "P000",
        "expensive_products",
    )
    assert case.evidence == CASE["evidence"]


def test_a_case_citing_a_missing_step_is_sent_back(engine):
    chat = FakeChat(
        [
            call("submit_case", **{**CASE, "evidence": ["night theft [step 1]"]}),
            call("stock_gaps", warehouse_id="W3", product_id="P153", reason="check"),
            call("submit_case", **CASE),
        ]
    )
    _, result = investigate(engine, "finding", "G-W3-P153", chat)
    assert result.status == "finished"
    assert "do not exist" in chat.sent[1]["messages"][-1]["content"]


def test_unknown_subject_is_refused(engine):
    with pytest.raises(LookupError):
        investigate(engine, "finding", "NOPE", FakeChat([]))


def test_an_error_outside_the_loop_marks_the_run_failed(engine):
    def broken_step(step):
        raise RuntimeError("Supabase went away")

    chat = FakeChat([call("stock_gaps", warehouse_id="W3", product_id="P153", reason="r")])
    run_id, result = investigate(engine, "risk_score", "W3:P000", chat, on_step=broken_step)
    assert result is None
    with Session(engine) as session:
        run = session.get(AgentRun, run_id)
    assert run.status == "failed" and "Supabase went away" in run.error


# ---- the batch -----------------------------------------------------------------------------


def test_candidates_are_top_risks_then_non_product_findings(engine):
    ids = [s.id for s in candidates(engine)]
    assert ids == [
        "W3:P000",
        "W3:P001",
        "W3:P002",
        "W3:P003",
        "W3:P004",
        "P-EMP010-writeoffs",
        "P-W1-W4-transfers",
    ]


def test_recently_finished_subjects_are_skipped(engine):
    store = RunStore(engine)
    subject = Subject("risk_score", "W3:P000", "W3", "P000")
    run_id = store.start_run("investigation", "batch", subject)
    assert "W3:P000" in [s.id for s in select_subjects(engine)]  # still running: not finished
    with engine.begin() as connection:
        connection.execute(update(AgentRun).values(status="finished"))
    assert "W3:P000" not in [s.id for s in select_subjects(engine)]
    # A finished run older than 7 days no longer counts.
    with engine.begin() as connection:
        connection.execute(
            update(AgentRun)
            .where(AgentRun.run_id == run_id)
            .values(started_at=datetime.now(UTC) - timedelta(days=8))
        )
    assert "W3:P000" in [s.id for s in select_subjects(engine)]


def test_batch_runs_each_subject_and_a_second_run_starts_none(engine):
    def finishing_reply():
        return [
            call("stock_gaps", warehouse_id="W3", product_id="P153", reason="gaps"),
            call("submit_case", **{**CASE, "evidence": ["gaps [step 1]"]}),
        ]

    chat = FakeChat([reply for _ in range(7) for reply in finishing_reply()])
    items = run_batch(engine, chat, log=lambda _: None, mode="single")
    assert len(items) == 7 and all(item.status == "finished" for item in items)
    assert run_batch(engine, FakeChat([]), log=lambda _: None, mode="single") == []


def test_batch_limit(engine):
    assert len(select_subjects(engine, limit=3)) == 3


def test_batch_investigations_can_use_sql_and_number_its_results(engine):
    class FakeRunner:
        def tools(self):
            from shrink.agent.loop import Tool, ToolOutput

            return [
                Tool(
                    "run_sql",
                    "Run SQL.",
                    {"query": {"type": "string"}},
                    required=["query"],
                    run=lambda query: ToolOutput("lost=52000", 1, "1 row(s)"),
                )
            ]

    chat = FakeChat(
        [
            call("run_sql", query="SELECT 1", reason="look back further"),
            call("submit_case", **{**CASE, "evidence": ["W3 lost 52000 [step 1]"]}),
        ]
    )
    _, result = investigate(engine, "risk_score", "W3:P000", chat, sql_runner=FakeRunner())
    assert result.status == "finished"
    assert "run_sql" in chat.sent[0]["tools"] and chat.sent[0]["tools"][-1] == "submit_case"
    assert "run_sql" in chat.sent[0]["messages"][0]["content"]  # the extra instructions
    assert chat.sent[1]["messages"][-1]["content"].startswith("[step 1] ")


def test_without_a_runner_there_is_no_sql_tool(engine):
    chat = FakeChat([call("submit_case", **{**CASE, "evidence": ["x [step 1]"]})] * 2)
    investigate(engine, "risk_score", "W3:P000", chat)
    assert "run_sql" not in chat.sent[0]["tools"]


@pytest.mark.parametrize(
    "claim, steps",
    [
        ("15 units missing [step 3]", [3]),
        ("does not fit [step 1, step 2, step 14]", [1, 2, 14]),  # written by Llama in T29
        ("night shift [steps 1, 2]", [1, 2]),
        ("[Step 4] and [step 5]", [4, 5]),
        ("trust me", []),
        ("see [stepping 9]", []),
    ],
)
def test_citation_forms(claim, steps):
    from shrink.agent.tools import cited_steps

    assert cited_steps(claim) == steps
