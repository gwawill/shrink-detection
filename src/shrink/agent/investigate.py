"""The investigator: explain one alert, risk score or finding, and write a case file (FR-14).

    uv run python -m shrink.agent.investigate risk_score W3:P153
    uv run python -m shrink.agent.investigate finding P-EMP010-writeoffs

This file holds the investigator's instructions and limits, and ties together the loop
(loop.py), the tools (tools.py) and saving (store.py). All three triggers call `investigate()`:
the daily batch (batch.py), the live watcher (watch.py) and the dashboard's button (manual.py).
"""

import argparse
from collections.abc import Callable
from typing import Any

from dotenv import load_dotenv
from sqlalchemy import Engine, select

from shrink.agent.client import ChatModel, DatabricksToolChat
from shrink.agent.loop import Limits, RunResult, run_agent, to_json
from shrink.agent.store import RunStore, Subject
from shrink.agent.tools import InvestigatorTools, format_rows
from shrink.brand import load_brand
from shrink.db.models import Alert, Finding, RiskScore

# How the instructions name the business, from the brand file (T44).
COMPANY = load_brand().description

LIMITS = Limits(rounds=8, tool_calls=12, model_calls=10, seconds=120)  # specs/agent.md 1.4

# T73: shared with the team (team.py). A warehouse with a real problem also holds many clean
# products. Without this rule the agents read the warehouse's notes and blamed its known
# fraudster for a product that had lost nothing. The second half matters because a quiet
# scenario can leave nothing in the last 30 days, which is all the other tools show: S2 wrote
# off its busiest product only twice in five months.
PRODUCT_RULE = """\
- When you are given a product, judge that product, not its warehouse. A finding or note
  about a warehouse, an employee, a dock or a route explains this product only if this
  product's own data shows it: that employee wrote this product off (event_breakdown with
  event_type adjusted, grouped by employee_id), its counts came up short (stock_gaps), its
  deliveries came through that dock, or its transfers arrived short. Notes and findings about
  other products, or about an employee in general, are not this product's data.
- list_findings for a warehouse and product also lists the findings with no product_id there:
  about an employee, a dock, a route or the whole warehouse. Use them to know who or what is
  flagged, then check whether this product's own data links to them. A finding row with this
  product's product_id is this product's own data.
- The link can be small. A quiet loss is spread thinly over many products, so even one or two
  write-offs of this product by an employee with an employee_writeoffs finding, or one short
  count at a warehouse with a many_small_losses finding, ties this product to that finding.
  Judge whether the link exists, not whether this product alone lost a lot.
- stock_gaps and event_breakdown only show the last 30 days, and a quiet loss can be older.
  If they show nothing for this product and you have run_sql, check the product's whole
  history in silver_stock_events before you decide, for example its write-offs per employee:
  SELECT employee_id, COUNT(*) AS writeoffs FROM silver_stock_events WHERE warehouse_id = 'W2'
  AND product_id = 'P042' AND event_type = 'adjusted' GROUP BY employee_id
- If this product's own data, over its whole history when you can see it, shows none of
  that, use pattern "unknown" with confidence "low", even when the warehouse has a known
  problem."""

INSTRUCTIONS = f"""\
You are a loss-prevention investigator at {COMPANY} with five
warehouses (W1 to W5). "Shrink" is stock that the books say we have but the shelf does not.
You are given one thing to investigate. Find out the most likely cause, using your tools.

The detection rules know four patterns of loss:
- many_small_losses: many products at one warehouse each come up a unit or two short with
  nothing recorded, far more than at the other warehouses (quiet insider theft). One product's
  loss is small, so check the warehouse-level finding, not just the product.
- employee_writeoffs: one employee makes clearly more manual write-offs (adjusted events) than
  colleagues do for the same amount of work, often of small, easy-to-sell items (fraud).
- transfer_mismatch: one warehouse sends transfers to another, and they arrive short.
- one_dock: deliveries at one dock are recorded as bigger than they really were, so later
  counts come up short (receiving errors).

How to work:
1. Start with list_findings for the warehouse and product. The detection rules may already
   point to a pattern.
2. Check the evidence yourself: stock_gaps for the gaps, then event_breakdown grouped by shift,
   employee_id or dock_id, to see whether the losses are concentrated on one of them.
3. Use search_notes if an incident report might explain it.
4. Use at most 6 tool calls. Then call submit_case.

Rules:
- Every result you get starts with a label like [step 2]. Each evidence claim must cite the
  steps it comes from, like "41 of 47 events were on the night shift [step 3]".
- Use only numbers you were given. Never invent ids, numbers or events.
- If the evidence does not clearly fit one pattern, use pattern "unknown" or confidence "low".
  An honest "not sure" is better than a confident wrong answer.
{PRODUCT_RULE}
"""


SQL_INSTRUCTIONS = """
You also have run_sql, for questions the other tools cannot answer, such as anything older than
30 days, or comparing with other warehouses. Call describe_tables before your first run_sql. If
a query fails, read the error and fix the query. Count SQL queries toward your 6 tool calls.
"""


def load_subject(engine: Engine, subject_type: str, subject_id: str) -> tuple[Subject, dict]:
    """The subject, and its row from Supabase. Raises LookupError if it does not exist."""
    with engine.connect() as connection:
        if subject_type == "alert":
            row = (
                connection.execute(select(Alert.__table__).where(Alert.alert_id == int(subject_id)))
                .mappings()
                .first()
            )
        elif subject_type == "risk_score":
            warehouse, _, product = subject_id.partition(":")
            row = (
                connection.execute(
                    select(RiskScore.__table__)
                    .where(RiskScore.warehouse_id == warehouse)
                    .where(RiskScore.product_id == product)
                )
                .mappings()
                .first()
            )
        elif subject_type == "finding":
            row = (
                connection.execute(
                    select(Finding.__table__).where(Finding.finding_id == subject_id)
                )
                .mappings()
                .first()
            )
        else:
            raise ValueError(f"unknown subject type {subject_type!r}")
    if row is None:
        raise LookupError(f"no {subject_type} {subject_id!r} in Supabase")
    row = {k: v for k, v in row.items() if k not in ("published_at", "created_at")}
    subject = Subject(subject_type, str(subject_id), row.get("warehouse_id"), row.get("product_id"))
    return subject, row


def task_text(subject: Subject, row: dict) -> str:
    what = {
        "alert": "a live alert: the risk model flagged this stock event as it happened",
        "risk_score": "a risk score: the model predicts shrink for this warehouse and product",
        "finding": "a finding from the detection rules",
    }[subject.type]
    return f"Investigate {what}.\n{format_rows([row])}"


def investigate(
    engine: Engine,
    subject_type: str,
    subject_id: str,
    chat: ChatModel,
    trigger: str = "manual",
    embedder_factory: Callable[[], Any] | None = None,
    limits: Limits = LIMITS,
    on_step: Callable | None = None,
    sql_runner: Any | None = None,
    run_id: int | None = None,
) -> tuple[int, RunResult | None]:
    """Run one investigation and save it. Returns (run_id, result); result is None if the run
    failed outside the loop (for example, Supabase went away).

    With a `sql_runner` (batch runs only, NFR-14), the agent also gets describe_tables and
    run_sql, so it can look beyond the last 30 days.

    Pass `run_id` when the run row was already created, as the API does so it can hand the run
    number back at once (T34). Otherwise a new run row is created here."""
    subject, row = load_subject(engine, subject_type, subject_id)
    store = RunStore(engine)
    if run_id is None:
        run_id = store.start_run("investigation", trigger, subject)
    tools = InvestigatorTools(engine, embedder_factory, subject.product_id)
    tool_list = tools.tools(search=embedder_factory is not None)
    instructions = INSTRUCTIONS
    if sql_runner is not None:
        sql_tools = sql_runner.tools()
        for tool in sql_tools:
            tool.run = tools.numbered(tool.run)  # so SQL results get [step n] labels too
        tool_list = tool_list[:-1] + sql_tools + tool_list[-1:]  # submit_case stays last
        instructions += SQL_INSTRUCTIONS

    def save_step(step):
        store.add_step(run_id, step)
        if on_step:
            on_step(step)

    try:
        result = run_agent(
            chat,
            instructions,
            task_text(subject, row),
            tool_list,
            limits,
            agent="investigator",
            on_step=save_step,
        )
        if result.result:
            store.save_investigation(run_id, subject, result.result)
        store.finish_run(run_id, result)
        return run_id, result
    except Exception as error:
        store.fail_run(run_id, f"{type(error).__name__}: {error}")
        return run_id, None


def default_embedder():
    from shrink.rag.index import Embedder  # loads fastembed, which is slow to import

    return Embedder()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Investigate one subject and save the case.")
    parser.add_argument("subject_type", choices=["alert", "risk_score", "finding"])
    parser.add_argument("subject_id", help="alert id, W3:P153 for a risk score, or finding id")
    args = parser.parse_args(argv)
    load_dotenv()
    from shrink.db.connection import make_engine

    run_id, result = investigate(
        make_engine(),
        args.subject_type,
        args.subject_id,
        DatabricksToolChat(),
        embedder_factory=default_embedder,
        on_step=lambda s: print(
            f"  round {s.round}: {s.kind:9} {s.tool_name or '':15} {s.reason or ''}"
            f"{' -> ' + s.result_summary if s.result_summary else ''}"
        ),
    )
    print(f"run {run_id}")
    print(to_json(result) if result else "failed outside the loop; see agent_runs.error")


if __name__ == "__main__":
    main()
