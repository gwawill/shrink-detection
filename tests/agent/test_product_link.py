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


def test_a_refusal_names_the_steps_that_could_count(engine):  # noqa: F811
    """S4 in T73's first check_agents run: the agent cited only notes, then gave up, although
    its own finding and dock breakdown for the product were there to cite."""
    tools = tools_for(engine)
    own = step(tools, tools.stock_gaps, warehouse_id="W3", product_id="P153")
    wide = step(tools, tools.event_breakdown, warehouse_id="W3", group_by="shift")
    with pytest.raises(ValueError, match=f"Steps {own} read P153's own data"):
        tools.check_product_link("many_small_losses", [f"night [step {wide}]"])
    empty = tools_for(engine, product="P999")
    with pytest.raises(ValueError, match="No step has read P999's own data yet"):
        empty.check_product_link("many_small_losses", ["night [step 1]"])


def test_an_empty_30_days_points_to_the_older_history(engine):  # noqa: F811
    """S2 in T73's first check_agents run: 30 empty days, and the agent never looked further."""
    tools = tools_for(engine)
    output = tools.event_breakdown(
        warehouse_id="W3", group_by="employee_id", product_id="P153", event_type="returned"
    )
    assert "Older history is not shown here" in output.text
    busy = tools.event_breakdown(warehouse_id="W3", group_by="shift", product_id="P153")
    assert "Older history" not in busy.text


def test_findings_for_a_product_also_show_the_warehouse_ones_but_do_not_count_them(engine):  # noqa: F811
    """S2 in T73: list_findings for W2:P051 hid EMP010's finding, so the agent never knew EMP010
    was flagged. Now it is listed, but it is not P051's own data for the check."""
    tools = tools_for(engine, product="P051")
    n = step(tools, tools.list_findings, warehouse_id="W2", product_id="P051")
    output = tools.list_findings(warehouse_id="W2", product_id="P051")
    assert "P-EMP010-writeoffs" in output.text and "Rows without a product_id" in output.text
    assert n not in tools.product_steps
    with pytest.raises(ValueError):
        tools.check_product_link("employee_writeoffs", [f"EMP010 is flagged [step {n}]"])
    # Without a warehouse the product filter stays strict.
    assert "P-EMP010-writeoffs" not in tools.list_findings(product_id="P051").text
    # The product's own finding still counts.
    own = tools_for(engine, product="P153")
    m = step(own, own.list_findings, warehouse_id="W3", product_id="P153")
    own.check_product_link("many_small_losses", [f"its own finding [step {m}]"])


def test_the_products_own_finding_counts_from_a_warehouse_wide_list(engine):  # noqa: F811
    """S1 in T73: the theft specialist listed every many_small_losses finding at W3 (no product
    filter) and cited the product's own row from it; the check wrongly refused that."""
    tools = tools_for(engine)
    n = step(tools, tools.list_findings, warehouse_id="W3", pattern="many_small_losses")
    tools.check_product_link("many_small_losses", [f"G-W3-P153 is its own finding [step {n}]"])
    other = tools_for(engine, product="P154")  # the same list holds no row for P154
    m = step(other, other.list_findings, warehouse_id="W3", pattern="many_small_losses")
    with pytest.raises(ValueError):
        other.check_product_link("many_small_losses", [f"W3 has small losses [step {m}]"])
