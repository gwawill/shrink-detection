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

    def run_sql(query):
        return ToolOutput("units | n -2 | 3", 1)

    query = step(tools, run_sql, query="SELECT ... WHERE product_id = 'P153'")
    wide = step(tools, tools.event_breakdown, warehouse_id="W3", group_by="shift")
    with pytest.raises(ValueError, match=f"Steps {query} read P153's own data"):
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


def test_a_reply_to_an_objection_is_reminded_which_steps_passed_the_check(engine):  # noqa: F811
    """T74: on S1 and S2 the critic called a checked link small or old, and the reply gave it up.
    The reply task now names the steps that passed the check. A brief that is not "fits", or
    cites no product step, gets no reminder."""
    from shrink.agent.team import Brief

    tools = tools_for(engine)
    team = Team(FakeChat([]), tools, "subject", Budget())
    wide = step(tools, tools.event_breakdown, warehouse_id="W3", group_by="shift")
    own = step(tools, tools.stock_gaps, warehouse_id="W3", product_id="P153")
    tasks = []
    team._helper = lambda agent, instructions, task, tools, base: tasks.append(task)

    evidence = [f"night [step {wide}]", f"units missing [step {own}]"]
    team.briefs["theft"] = Brief("theft", "fits", "Theft.", evidence, "high")
    team.run_reply("theft", "the loss is small and old")
    assert (
        f"passed the automatic check that it cites this product's own data: [step {own}]."
        in (tasks[-1])
    )
    assert "older than 30 days still counts" in tasks[-1]

    team.briefs["theft"] = Brief("theft", "unclear", "Maybe.", evidence, "low")
    team.run_reply("theft", "why unclear?")
    assert "passed the automatic check" not in tasks[-1]


def test_the_critic_may_not_object_that_a_checked_link_is_small_or_old():
    from shrink.agent import team

    assert "Do not object that the product's own link is small" in team.CRITIC_INSTRUCTIONS
    assert "older than 30 days" in team.CRITIC_INSTRUCTIONS


def test_a_reply_cannot_drop_a_checked_fits_but_may_lower_its_confidence(engine):  # noqa: F811
    """T74, widened: on S1 the reply still said "does_not_fit" while citing the product's own
    short count. A checked link is a fact in the data, so a reply keeps "fits"."""
    from shrink.agent.team import Brief

    tools = tools_for(engine)
    team = Team(FakeChat([]), tools, "subject", Budget())
    own = step(tools, tools.stock_gaps, warehouse_id="W3", product_id="P153")
    evidence = [f"units missing [step {own}]"]
    brief = team._brief_tool("theft", keep_fits=True)
    with pytest.raises(ValueError, match='Keep "fits"'):
        brief.run(verdict="does_not_fit", claim="Too old.", evidence=evidence, confidence="high")
    brief.run(verdict="fits", claim="Small but real.", evidence=evidence, confidence="low")

    # A reply that never finishes keeps the checked "fits", at low confidence.
    team._helper = lambda *args: None
    team.briefs["theft"] = Brief("theft", "fits", "Theft.", evidence, "high")
    kept = team.run_reply("theft", "the loss is old")
    assert (kept.verdict, kept.confidence) == ("fits", "low")


def test_a_fits_without_product_steps_can_still_be_dropped(engine):  # noqa: F811
    """Without a product step behind it (no product subject), a reply may change its mind."""
    from shrink.agent.team import Brief

    tools = tools_for(engine, product=None)
    team = Team(FakeChat([]), tools, "subject", Budget())
    wide = step(tools, tools.event_breakdown, warehouse_id="W3", group_by="shift")
    team._helper = lambda *args: None
    team.briefs["theft"] = Brief("theft", "fits", "Theft.", [f"night [step {wide}]"], "high")
    assert team.run_reply("theft", "weak").verdict is None


def test_a_refusal_names_the_step_that_clearly_shows_the_link(engine):  # noqa: F811
    """T75: in run 179 the investigator gave up although its step 3 showed the product's
    deliveries through the flagged dock. A query is not named, because we cannot read it."""
    tools = tools_for(engine)

    def run_sql(query):
        return ToolOutput("units | n -2 | 3", 1)

    query = step(tools, run_sql, query="SELECT ... WHERE product_id = 'P153'")
    gaps = step(tools, tools.stock_gaps, warehouse_id="W3", product_id="P153")
    wide = step(tools, tools.event_breakdown, warehouse_id="W3", group_by="shift")
    with pytest.raises(ValueError, match=rf"Step\(s\) {gaps} show this link in P153's own data"):
        tools.check_product_link("many_small_losses", [f"night [step {wide}]"])
    with pytest.raises(ValueError, match=f"Steps {query}, {gaps} read"):
        tools.check_product_link("transfer_mismatch", [f"night [step {wide}]"])


def test_the_coordinator_must_name_a_pattern_whose_checked_fits_stands(engine):  # noqa: F811
    """T75: in run 176 the write-offs "fits" survived its reply, yet the coordinator answered
    "unknown". With no checked "fits", "unknown" stays allowed."""
    from shrink.agent.team import Brief

    tools = tools_for(engine)
    team = Team(FakeChat([]), tools, "subject", Budget())
    team.check_checked_fits("unknown")  # no briefs yet
    gaps = step(tools, tools.stock_gaps, warehouse_id="W3", product_id="P153")
    team.briefs["theft"] = Brief("theft", "fits", "Theft.", [f"gaps [step {gaps}]"], "low")
    team.briefs["receiving"] = Brief("receiving", "does_not_fit", "No.", ["[step 1]"], "high")
    with pytest.raises(ValueError, match=rf"many_small_losses \(\[step {gaps}\]\)"):
        team.check_checked_fits("unknown")
    with pytest.raises(ValueError):
        team.check_checked_fits("one_dock")
    team.check_checked_fits("many_small_losses")


def test_stock_gaps_alone_do_not_show_transfers_but_transfer_events_do(engine):  # noqa: F811
    """T75: stock_gaps always names the transfer columns, even at zero, so it used to count as
    transfer evidence for any product."""
    tools = tools_for(engine)
    gaps = step(tools, tools.stock_gaps, warehouse_id="W3", product_id="P153")
    with pytest.raises(ValueError):
        tools.check_product_link("transfer_mismatch", [f"gaps [step {gaps}]"])

    def event_breakdown(**values):
        return ToolOutput("event_type | events\ntransferred_in | 4", 1)

    events = step(tools, event_breakdown, warehouse_id="W3", product_id="P153")
    tools.check_product_link("transfer_mismatch", [f"4 transfers arrived [step {events}]"])
