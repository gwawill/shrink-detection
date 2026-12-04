"""Tests for T73's product-link check: naming a pattern for a product needs a cited step from
that product's own data that shows the link. Warehouse-wide steps and notes are not enough.

The data is test_investigator's: W3:P153 has gaps and night-shift receipts handled by EMP001 and
EMP002; EMP010 at W2 has an employee_writeoffs finding; dock W3-D1 has none.
"""

from datetime import datetime

import pytest
from sqlalchemy import insert
from test_investigator import engine  # noqa: F401  (engine is a pytest fixture)

from shrink.agent.fake import FakeChat
from shrink.agent.loop import ToolOutput
from shrink.agent.team import Budget, Team
from shrink.agent.tools import InvestigatorTools
from shrink.db.models import RecentEvent

pytestmark = pytest.mark.usefixtures("product_link_check")


def tools_for(engine, product="P153"):  # noqa: F811
    return InvestigatorTools(engine, product_id=product)


def step(tools, run, **values):
    """Run one tool through the [step n] labelling, as the agents do."""
    tools.numbered(run)(**values)
    return tools.steps


def test_a_warehouse_wide_step_cannot_explain_a_product(engine):  # noqa: F811
    tools = tools_for(engine)
    n = step(tools, tools.event_breakdown, warehouse_id="W3", group_by="shift")
    with pytest.raises(ValueError, match="P153's own data"):
        tools.check_product_link("many_small_losses", [f"most events at night [step {n}]"])


def test_a_stock_gap_on_the_product_explains_many_small_losses(engine):  # noqa: F811
    tools = tools_for(engine)
    n = step(tools, tools.stock_gaps, warehouse_id="W3", product_id="P153")
    tools.check_product_link("many_small_losses", [f"units missing [step {n}]"])


def test_unknown_and_subjects_without_a_product_are_never_refused(engine):  # noqa: F811
    tools = tools_for(engine)
    tools.check_product_link("unknown", ["nothing found [step 1]"])
    no_product = tools_for(engine, product=None)
    no_product.check_product_link("employee_writeoffs", ["EMP010 writes off a lot [step 1]"])


def test_write_offs_need_a_flagged_employee_on_this_product(engine):  # noqa: F811
    """Quiet 3 in T69: one honest colleague's write-off of the product is not EMP010's."""
    tools = tools_for(engine)
    n = step(
        tools, tools.event_breakdown, warehouse_id="W3", group_by="employee_id", product_id="P153"
    )
    with pytest.raises(ValueError, match="employee_writeoffs finding"):
        tools.check_product_link("employee_writeoffs", [f"write-offs [step {n}]"])

    with engine.begin() as connection:
        connection.execute(
            insert(RecentEvent),
            {
                "event_id": "E-W",
                "event_time": datetime(2025, 6, 29, 20),
                "event_type": "adjusted",
                "warehouse_id": "W3",
                "product_id": "P153",
                "quantity": -2,
                "unit_price": 240.0,
                "employee_id": "EMP010",
                "shift": "evening",
                "dock_id": None,
            },
        )
    n = step(
        tools, tools.event_breakdown, warehouse_id="W3", group_by="employee_id", product_id="P153"
    )
    tools.check_product_link("employee_writeoffs", [f"EMP010 wrote it off [step {n}]"])


def test_sql_that_names_the_product_counts_but_a_notes_search_does_not(engine):  # noqa: F811
    """S2 in T73: only the whole history (run_sql) showed EMP010's write-offs of the product."""
    tools = tools_for(engine)

    def search_notes(**values):
        return ToolOutput("EMP010 wrote off P153 without a witness", 1)

    def run_sql(query):
        return ToolOutput("employee_id | writeoffs\nEMP010 | 2", 1)

    notes = step(tools, search_notes, query="P153 write-offs")
    with pytest.raises(ValueError):
        tools.check_product_link("employee_writeoffs", [f"a note says so [step {notes}]"])
    elsewhere = step(tools, run_sql, query="SELECT employee_id FROM silver_stock_events")
    with pytest.raises(ValueError):
        tools.check_product_link("employee_writeoffs", [f"EMP010 [step {elsewhere}]"])
    sql = step(tools, run_sql, query="SELECT ... WHERE product_id = 'p153'")
    tools.check_product_link("employee_writeoffs", [f"EMP010 wrote it off twice [step {sql}]"])


def test_one_dock_needs_a_flagged_dock(engine):  # noqa: F811
    """W3-D1 receives P153 but has no one_dock finding."""
    tools = tools_for(engine)
    n = step(tools, tools.event_breakdown, warehouse_id="W3", group_by="dock_id", product_id="P153")
    with pytest.raises(ValueError, match="one_dock finding"):
        tools.check_product_link("one_dock", [f"all through W3-D1 [step {n}]"])


def test_a_specialist_cannot_say_fits_without_the_product_link(engine):  # noqa: F811
    tools = tools_for(engine)
    team = Team(FakeChat([]), tools, "subject", Budget())
    brief = team._brief_tool("writeoffs")
    n = step(tools, tools.list_findings, warehouse_id="W2", pattern="employee_writeoffs")
    evidence = [f"EMP010 is flagged [step {n}]"]
    with pytest.raises(ValueError, match="P153's own data"):
        brief.run(verdict="fits", claim="EMP010 did it.", evidence=evidence, confidence="high")
    brief.run(verdict="unclear", claim="Not this product.", evidence=evidence, confidence="low")
