"""The discovery agent: find a kind of shrink the rules do not know, and prove a rule for it.

    uv run python -m shrink.agent.discover

(specs/agent.md, Part D; T31.) The four detection rules explain most losses. Some they cannot:
those findings are labelled "unexplained". The explorer does what a good analyst would:

    survey      look at the unexplained findings and the events behind them (run_sql)
    theorise    say what they might have in common
    test        write the theory as a rule (a SQL query) and score it (backtest_check)
    refine      change or drop it, test again
    submit      hand in the best 1 to 3 rules (submit_findings), or none if nothing holds up

A **rule** is one SELECT that returns the places it flags (warehouse_id, product_id). It must
read only the dates between the placeholders `:start_date` and `:end_date`, so the same rule
can be run on any period. It may not name product, employee or warehouse ids: a rule has to
describe *behaviour*, or the agent could just list the products it read off the findings.

backtest_check scores a rule on the **development** period only. When the run ends, each
submitted rule is scored once on the **held-out** period, which the agent never saw scores for,
and saved in `candidate_checks`. A person reads them on the Agents tab and decides.
"""

import argparse
import re
from datetime import date
from typing import Any

import pandas as pd
import sqlglot
from dotenv import load_dotenv
from sqlalchemy import Engine, insert
from sqlglot import exp

from shrink.agent.backtest import Period, Scores, backtest, known_pairs, split_periods
from shrink.agent.client import ChatModel, DatabricksToolChat
from shrink.agent.loop import Limits, RunResult, Tool, ToolOutput, run_agent, to_json
from shrink.agent.sql import check_sql
from shrink.agent.store import RunStore
from shrink.db.models import CandidateCheck

LIMITS = Limits(rounds=20, tool_calls=45, model_calls=25, seconds=1200)  # specs/agent.md 1.4
MAX_BACKTESTS = 15
MAX_RULES = 3
MIN_THEORIES = 3  # backtests needed before an empty "nothing holds up" submission is accepted
# A rule may only read behaviour, never the outcome it is meant to predict. Reading the findings
# or the gaps would let a rule simply flag "places that lost stock" and score perfectly while
# discovering nothing (a real run tried exactly that).
RULE_TABLES = ("silver_stock_events", "bronze_products", "bronze_warehouses", "bronze_employees")
RULE_ROW_LIMIT = 2000  # more than the 1,000 warehouse-product pairs there are
_ID_LITERAL = re.compile(r"^\s*(P\d{3}|EMP\d{3}|W\d{1,2}(-D\d{1,2})?)\s*$", re.IGNORECASE)

INSTRUCTIONS = """\
You are a loss-prevention data analyst at a sportswear distribution company with five
warehouses (W1 to W5). "Shrink" is stock the books say we have but the shelf does not.

The detection rules know four patterns: expensive products stolen on the night shift, one
employee's write-offs, transfers arriving short, and deliveries over-recorded at one dock. Some
losses fit none of them; their findings are labelled pattern = 'unexplained'. Your job: find
out what those losses have in common, write a rule that flags them, and prove it works.

Work in this order:
1. Survey. Call describe_tables. Use run_sql to look at the unexplained findings in
   gold_shrink_findings, and at the events behind them in silver_stock_events. Aggregate with
   GROUP BY; you only get 50 rows back. Good analysts:
   - look at every event type, not just sales, and compare the counts of each type;
   - compare each employee's mix of event types with their colleagues at the same warehouse;
   - compare the places that lose stock with places that do not, on the same measures;
   - look for events that do not fit the others around them.
2. Theorise. Say in one sentence what you think is happening.
3. Test. Write the theory as a rule and score it with backtest_check.
4. Refine. Change or drop the theory based on the scores, then test again. If a theory scores
   badly, go back to the survey and try a different one: test at least 3 different theories
   before deciding that nothing holds up.
5. Call submit_findings with your best 1 to 3 rules, or an empty list if nothing holds up.

A rule is one SELECT that returns the columns warehouse_id and product_id, one row per place it
flags. It must only use data between :start_date and :end_date, for example
  WHERE event_time >= :start_date AND event_time < :end_date
A rule may only read silver_stock_events and the bronze_products, bronze_warehouses and
bronze_employees reference tables: it must predict losses from behaviour, so it may not read
the findings or the gaps it is scored against. It must not name product, employee or warehouse
ids: describe the behaviour, so the rule would also catch the same trick somewhere else.

backtest_check scores a rule on the development period:
- precision: the share of flagged places that really lost stock (aim for 70% or more)
- explained loss: the share of the unexplained losses the rule covers (higher is better)
- overlap: the share of flagged places the existing rules already explain (keep it low)

Rules:
- Use only numbers from your results. Never invent them.
- If a query fails, read the error and fix it.
- An honest empty submission is better than a rule that does not hold up.
"""


def check_rule(sql: str) -> str:
    """A rule passes the SQL safety check, uses both date placeholders, and names no ids."""
    checked = check_sql(sql, add_limit=False)
    query = sqlglot.parse_one(checked, read="databricks")
    names = {placeholder.name for placeholder in query.find_all(exp.Placeholder)}
    missing = {"start_date", "end_date"} - names
    if missing:
        raise ValueError(
            "a rule must use both :start_date and :end_date to limit its dates; missing "
            + ", ".join(f":{name}" for name in sorted(missing))
        )
    for literal in query.find_all(exp.Literal):
        if literal.is_string and _ID_LITERAL.match(literal.this):
            raise ValueError(
                f"a rule must not name ids such as {literal.this!r}; describe the behaviour"
            )
    cte_names = {cte.alias_or_name.lower() for cte in query.find_all(exp.CTE)}
    for table in query.find_all(exp.Table):
        name = table.name.lower()
        if name not in RULE_TABLES and not (not table.db and name in cte_names):
            raise ValueError(
                f"a rule may not read {table.name}: it must predict losses from behaviour, so "
                f"it may only read {', '.join(RULE_TABLES)}"
            )
    return checked


class Explorer:
    """The explorer's tools, and the history its rules are scored against."""

    def __init__(self, runner: Any):
        self.runner = runner
        self.backtests = 0
        self.positions: pd.DataFrame | None = None
        self.known: set[tuple[str, str]] = set()
        self.development: Period | None = None
        self.held_out: Period | None = None
        self.unexplained = pd.DataFrame()

    def load_history(self) -> None:
        """Read, once, every count-day gap and the current findings from Databricks."""
        columns, rows, _ = self.runner.query(
            "SELECT warehouse_id, product_id, CAST(date AS STRING) AS date, gap_units, gap_value "
            "FROM gold_daily_position WHERE gap_units IS NOT NULL",
            row_limit=100_000,
        )
        positions = pd.DataFrame(rows, columns=columns)
        positions["date"] = pd.to_datetime(positions["date"]).dt.date
        positions["gap_units"] = pd.to_numeric(positions["gap_units"])
        positions["gap_value"] = pd.to_numeric(positions["gap_value"])
        self.positions = positions

        columns, rows, _ = self.runner.query(
            "SELECT level, pattern, warehouse_id, product_id, value FROM gold_shrink_findings",
            row_limit=10_000,
        )
        findings = pd.DataFrame(rows, columns=columns)
        findings["value"] = pd.to_numeric(findings["value"])
        self.known = known_pairs(findings)
        self.unexplained = findings[
            (findings["level"] == "product") & (findings["pattern"] == "unexplained")
        ]
        self.development, self.held_out = split_periods(
            positions["date"].min(), positions["date"].max()
        )

    def task(self) -> str:
        by_warehouse = (
            self.unexplained.groupby("warehouse_id")["value"].agg(["count", "sum"]).reset_index()
        )
        lines = [
            f"{row.warehouse_id}: {row['count']} unexplained product finding(s), ${row['sum']:,.0f}"
            for _, row in by_warehouse.iterrows()
        ]
        return (
            "Find the cause of the unexplained losses.\n"
            + ("\n".join(lines) if lines else "There are no unexplained findings right now.")
            + f"\n\nThe development period, which backtest_check scores, runs from "
            f"{self.development.start} to {self.development.end}."
        )

    def flags(self, rule_sql: str, period: Period) -> pd.DataFrame:
        checked = check_rule(rule_sql)
        columns, rows, _ = self.runner.query(
            checked,
            row_limit=RULE_ROW_LIMIT,
            parameters={
                "start_date": period.start.isoformat(),
                # The placeholder is used as "before end_date", so pass the day after the last.
                "end_date": (pd.Timestamp(period.end) + pd.Timedelta(days=1)).date().isoformat(),
            },
        )
        if not {"warehouse_id", "product_id"} <= set(columns):
            raise ValueError(
                f"a rule must return warehouse_id and product_id columns; it returned {columns}"
            )
        return pd.DataFrame(rows, columns=columns)

    def score(self, rule_sql: str, period: Period) -> Scores:
        return backtest(self.flags(rule_sql, period), self.positions, self.known, period)

    # -- tools --

    def backtest_check(self, name, hypothesis, rule_sql) -> ToolOutput:
        if self.backtests >= MAX_BACKTESTS:
            raise ValueError(f"you have used all {MAX_BACKTESTS} backtests; submit your findings")
        if not str(hypothesis).strip():
            raise ValueError("say in hypothesis what you think is happening")
        self.backtests += 1
        scores = self.score(rule_sql, self.development)
        text = (
            f"Rule {name!r} ({self.backtests} of {MAX_BACKTESTS} backtests used)\n"
            f"{scores.text()}\n{scores.real_gap_pairs} places really lost stock in this period."
        )
        summary = (
            f"precision {scores.precision:.0%}, explained {scores.explained_loss:.0%}, "
            f"overlap {scores.overlap:.0%}"
        )
        return ToolOutput(text, scores.flagged, summary)

    def check_findings(self, rules) -> None:
        if not isinstance(rules, list) or len(rules) > MAX_RULES:
            raise ValueError(f"rules must be a list of 0 to {MAX_RULES} rules")
        if not rules and self.backtests < MIN_THEORIES:
            raise ValueError(
                f"you have tested {self.backtests} theory(ies); test at least {MIN_THEORIES} "
                "different theories with backtest_check before deciding nothing holds up"
            )
        for rule in rules:
            if not isinstance(rule, dict):
                raise ValueError("each rule needs a name, a hypothesis and its sql")
            for field in ("name", "hypothesis", "sql"):
                if not str(rule.get(field, "")).strip():
                    raise ValueError(f"a rule is missing its {field}")
            check_rule(rule["sql"])

    def tools(self) -> list[Tool]:
        rule = {"type": "string", "description": "One SELECT returning warehouse_id, product_id."}
        return [
            *self.runner.tools(),
            Tool(
                "backtest_check",
                "Score a candidate rule on the development period: precision, explained loss "
                "and overlap.",
                {
                    "name": {"type": "string", "description": "A short name for the rule."},
                    "hypothesis": {
                        "type": "string",
                        "description": "One sentence: what you think is happening.",
                    },
                    "rule_sql": rule,
                },
                required=["name", "hypothesis", "rule_sql"],
                run=self.backtest_check,
            ),
            Tool(
                "submit_findings",
                "Finish with your best 1 to 3 rules, or an empty list if nothing holds up.",
                {
                    "rules": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "hypothesis": {"type": "string"},
                                "sql": rule,
                            },
                            "required": ["name", "hypothesis", "sql"],
                        },
                    }
                },
                required=["rules"],
                run=self.check_findings,
                finishing=True,
            ),
        ]


def _scores_row(prefix: str, scores: Scores | None) -> dict[str, float | None]:
    return {
        f"{prefix}_precision": scores.precision if scores else None,
        f"{prefix}_explained_loss": scores.explained_loss if scores else None,
        f"{prefix}_overlap": scores.overlap if scores else None,
    }


def discover(
    engine: Engine,
    chat: ChatModel,
    runner: Any,
    trigger: str = "manual",
    limits: Limits = LIMITS,
    on_step=None,
    run_id: int | None = None,
) -> tuple[int, RunResult | None]:
    """Run the explorer, then score each submitted rule on both periods and save it.

    Pass `run_id` when the run row was already created, as the API does (T39)."""
    store = RunStore(engine)
    if run_id is None:
        run_id = store.start_run("discovery", trigger)

    def save_step(step):
        store.add_step(run_id, step)
        if on_step:
            on_step(step)

    try:
        explorer = Explorer(runner)
        explorer.load_history()
        result = run_agent(
            chat, INSTRUCTIONS, explorer.task(), explorer.tools(), limits, "explorer", save_step
        )
        for rule in (result.result or {}).get("rules", []):
            scored = {}
            for prefix, period in (("dev", explorer.development), ("heldout", explorer.held_out)):
                try:
                    scored.update(_scores_row(prefix, explorer.score(rule["sql"], period)))
                except Exception:
                    scored.update(_scores_row(prefix, None))  # saved, with empty scores
            with engine.begin() as connection:
                connection.execute(
                    insert(CandidateCheck).values(
                        run_id=run_id,
                        name=str(rule["name"])[:200],
                        hypothesis=str(rule["hypothesis"]),
                        sql=str(rule["sql"]),
                        **scored,
                    )
                )
        store.finish_run(run_id, result)
        return run_id, result
    except Exception as error:
        store.fail_run(run_id, f"{type(error).__name__}: {error}")
        return run_id, None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Look for a kind of shrink the rules miss.")
    parser.parse_args(argv)
    load_dotenv()
    from shrink.agent.sql import SqlRunner
    from shrink.db.connection import make_engine

    started = date.today()
    run_id, result = discover(
        make_engine(),
        DatabricksToolChat(),
        SqlRunner(),
        on_step=lambda s: print(
            f"  round {s.round:2}: {s.kind:9} {s.tool_name or '':15} {(s.reason or '')[:80]}"
            f"{' -> ' + s.result_summary if s.result_summary else ''}"
            + (
                f"\n        {s.arguments.get('query') or s.arguments.get('rule_sql')}"
                if s.arguments and (s.arguments.get("query") or s.arguments.get("rule_sql"))
                else ""
            )
        ),
    )
    print(f"run {run_id} ({started})")
    print(to_json(result) if result else "failed outside the loop; see agent_runs.error")


if __name__ == "__main__":
    main()
