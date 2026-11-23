"""The SQL tool: agents write their own read-only SQL against Databricks (specs/agent.md, Part B).

    uv run python -m shrink.agent.sql "Which warehouse lost the most money in May 2025?"

The investigator's other tools only answer questions we prepared, over the last 30 days. This
tool lets an agent ask anything, over the whole history, by writing a SQL query itself. When a
query fails, the error goes back to the agent so it can fix it and try again ("text-to-SQL").

Letting a model write SQL needs care, so every query passes three layers of safety (NFR-13):

1. **Checked before running.** `sqlglot` reads the query into a tree we can inspect. It must be
   exactly one SELECT, may only read the tables in ALLOWED_TABLES, and may not read files
   (no `read_files(...)`, no `/Volumes/` paths, no `parquet.\\`...\\`` style paths).
2. **Caps.** LIMIT 50 is added when missing, and a query is cancelled after 50 seconds.
3. **A read-only login, when set up.** If SQL_READER_CLIENT_ID and SQL_READER_CLIENT_SECRET are
   set, queries run as a service principal that may only SELECT from the allowed tables. If not,
   queries run as you, and layers 1 and 2 are the protection.

Queries run on the workspace's SQL warehouse through the Statement Execution API: Databricks'
web address for "run this SQL and give me the rows".
"""

import argparse
import os
import time
from typing import Any

import sqlglot
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import (
    ExecuteStatementRequestOnWaitTimeout,
    StatementParameterListItem,
    StatementState,
)
from dotenv import load_dotenv
from sqlglot import exp

from shrink.agent.loop import Limits, Tool, ToolOutput, run_agent, to_json
from shrink.agent.tools import format_rows
from shrink.pipeline.config import CATALOG, SCHEMA

MAX_ROWS = 50
WAIT_SECONDS = 50  # the API's longest wait; it also covers a sleeping warehouse waking up

# The tables an agent may read, with one line each on what a row is (section 3.3 of the spec).
ALLOWED_TABLES = {
    "silver_stock_events": "one cleaned stock event (history and live), with product and "
    "warehouse details joined in",
    "gold_daily_position": "one warehouse + product + day: movements, counted stock and the gap "
    "(gap_units > 0 means stock is missing; gap_value is that in dollars)",
    "gold_shrink_findings": "one finding from the detection rules",
    "gold_risk_scores": "one warehouse + product: predicted risk of shrink in the next 30 days",
    "bronze_products": "reference: one product, with its name, category and price",
    "bronze_warehouses": "reference: one warehouse, with its name and city",
    "bronze_employees": "reference: one employee, with their warehouse and role",
}

# Statements that change things. Any of these anywhere in the query means "refuse".
_FORBIDDEN = tuple(
    getattr(exp, name)
    for name in (
        "Insert",
        "Update",
        "Delete",
        "Drop",
        "Create",
        "Alter",
        "Merge",
        "Command",
        "TruncateTable",
        "Copy",
        "Use",
        "Set",
        "Grant",
    )
    if hasattr(exp, name)
)
_FILE_HINTS = ("/volumes/", "dbfs:", "s3://", "abfss://", "gs://", "file:")


def check_sql(sql: str, add_limit: bool = True) -> str:
    """Layer 1. Return the query as it will run (with a LIMIT), or raise ValueError saying why
    it is refused. The message is written for the agent, so it can fix its query."""
    try:
        statements = [s for s in sqlglot.parse(sql, read="databricks") if s is not None]
    except sqlglot.errors.ParseError as error:
        raise ValueError(f"the query could not be read: {str(error).splitlines()[0]}") from None
    if len(statements) != 1:
        raise ValueError("send exactly one statement (no semicolons between queries)")
    query = statements[0]
    if not isinstance(query, exp.Select | exp.Union):
        raise ValueError("only SELECT queries are allowed")
    for node in query.walk():
        if isinstance(node, _FORBIDDEN):
            raise ValueError(f"{type(node).__name__.upper()} is not allowed; only SELECT")

    for literal in query.find_all(exp.Literal):
        if literal.is_string and any(h in literal.this.lower() for h in _FILE_HINTS):
            raise ValueError("reading files is not allowed; use the tables")
    cte_names = {cte.alias_or_name.lower() for cte in query.find_all(exp.CTE)}
    for table in query.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise ValueError("table functions such as read_files are not allowed; use the tables")
        name = table.name.lower()
        if not table.db and name in cte_names:
            continue  # a name defined in this query's own WITH clause
        if table.catalog and table.catalog.lower() != CATALOG:
            raise ValueError(f"only the {CATALOG} catalog is allowed")
        if table.db and table.db.lower() != SCHEMA:
            raise ValueError(f"only tables in {SCHEMA} are allowed, not {table.db}")
        if name not in ALLOWED_TABLES:
            raise ValueError(
                f"table {table.name!r} is not allowed. Allowed: {', '.join(ALLOWED_TABLES)}"
            )

    if add_limit and query.args.get("limit") is None:
        query = query.limit(MAX_ROWS)
    return query.sql(dialect="databricks")


def _reader_client() -> WorkspaceClient:
    """Layer 3: the read-only service principal if it is set up, otherwise the normal login."""
    client_id = os.environ.get("SQL_READER_CLIENT_ID", "").strip()
    secret = os.environ.get("SQL_READER_CLIENT_SECRET", "").strip()
    if client_id and secret:
        host = WorkspaceClient().config.host
        return WorkspaceClient(host=host, client_id=client_id, client_secret=secret)
    return WorkspaceClient()


class SqlRunner:
    """Runs checked queries on the SQL warehouse. One runner can serve a whole batch."""

    def __init__(self, client: WorkspaceClient | None = None, warehouse_id: str | None = None):
        self.client = client or _reader_client()
        self.read_only_login = bool(os.environ.get("SQL_READER_CLIENT_ID", "").strip())
        self.warehouse_id = warehouse_id or os.environ.get("SQL_WAREHOUSE_ID") or self._find()
        self._tables_text: str | None = None

    def _find(self) -> str:
        """Free Edition has one warehouse ("Serverless Starter Warehouse"); use the first."""
        for warehouse in self.client.warehouses.list():
            return warehouse.id
        raise RuntimeError("No SQL warehouse found. Set SQL_WAREHOUSE_ID in .env.")

    def query(
        self, sql: str, row_limit: int = MAX_ROWS, parameters: dict[str, str] | None = None
    ) -> tuple[list[str], list[list[Any]], int]:
        """Run SQL as-is (already checked). Returns (columns, rows, total row count).

        `parameters` fills in placeholders such as `:start_date`. Databricks substitutes them
        safely, as values, never by pasting text into the query."""
        response = self.client.statement_execution.execute_statement(
            statement=sql,
            warehouse_id=self.warehouse_id,
            catalog=CATALOG,
            schema=SCHEMA,
            wait_timeout=f"{WAIT_SECONDS}s",
            on_wait_timeout=ExecuteStatementRequestOnWaitTimeout.CANCEL,  # after 50 s: give up
            row_limit=row_limit,
            parameters=[
                StatementParameterListItem(name=name, value=value, type="DATE")
                for name, value in (parameters or {}).items()
            ]
            or None,
        )
        state = response.status.state if response.status else None
        if state != StatementState.SUCCEEDED:
            error = response.status.error.message if response.status.error else str(state)
            raise ValueError(f"the query failed: {error}")
        columns = [c.name for c in response.manifest.schema.columns]
        rows = (response.result.data_array if response.result else None) or []
        total = response.manifest.total_row_count or len(rows)
        return columns, rows, total

    def run_sql(self, query: str) -> ToolOutput:
        """The tool: check, run, and format at most 50 rows."""
        checked = check_sql(query)
        started = time.monotonic()
        columns, rows, total = self.query(checked)
        records = [dict(zip(columns, row, strict=False)) for row in rows]
        text = format_rows(records, total, "The query returned no rows.")
        took = time.monotonic() - started
        return ToolOutput(text, len(records), f"{total} row(s) in {took:.0f} s")

    def describe_tables(self) -> ToolOutput:
        """The tool: the allowed tables, what a row is, and their columns. Read live from the
        catalog once, then remembered, so it always matches the real tables."""
        if self._tables_text is None:
            names = ", ".join(f"'{name}'" for name in ALLOWED_TABLES)
            columns, rows, _ = self.query(
                "SELECT table_name, column_name, data_type "
                f"FROM {CATALOG}.information_schema.columns "
                f"WHERE table_schema = '{SCHEMA}' AND table_name IN ({names}) "
                "ORDER BY table_name, ordinal_position LIMIT 500",
                row_limit=500,  # our own query, not the agent's: every column, not just 50
            )
            by_table: dict[str, list[str]] = {}
            for table, column, kind in rows:
                by_table.setdefault(table, []).append(f"{column} {kind.lower()}")
            self._tables_text = "\n".join(
                f"{name}: {meaning}.\n  columns: {', '.join(by_table.get(name, ['(not found)']))}"
                for name, meaning in ALLOWED_TABLES.items()
            )
        return ToolOutput(self._tables_text, len(ALLOWED_TABLES), "the allowed tables")

    def tools(self) -> list[Tool]:
        """The two tools, ready to add to an agent's tool list."""
        return [
            Tool(
                "describe_tables",
                "List the tables you may query with run_sql, and their columns. Call it "
                "before your first run_sql.",
                run=self.describe_tables,
            ),
            Tool(
                "run_sql",
                "Run one read-only SQL SELECT on the full history in Databricks (Spark SQL). "
                f"At most {MAX_ROWS} rows come back, so aggregate with GROUP BY where you can. "
                "If it fails you get the error, so you can fix the query.",
                {"query": {"type": "string", "description": "One SELECT statement."}},
                required=["query"],
                run=self.run_sql,
            ),
        ]


# ---- a small analyst agent, to try the tool on its own (SC-11) ------------------------------

ANALYST_INSTRUCTIONS = """\
You are a data analyst for a sportswear distribution company with five warehouses (W1 to W5).
"Shrink" is stock that the books say we have but the shelf does not. Answer the question by
querying the data: call describe_tables first, then run_sql. If a query fails, read the error,
fix the query and try again. Use only numbers from your query results. Then call submit_answer.
"""


def ask(question: str, runner: SqlRunner, chat, on_step=None):
    tools = [
        *runner.tools(),
        Tool(
            "submit_answer",
            "Finish with your answer.",
            {
                "answer": {"type": "string", "description": "The answer, in one or two sentences."},
                "sql": {"type": "string", "description": "The query the answer is based on."},
            },
            required=["answer", "sql"],
            finishing=True,
        ),
    ]
    limits = Limits(rounds=8, tool_calls=8, model_calls=10, seconds=240)
    return run_agent(chat, ANALYST_INSTRUCTIONS, question, tools, limits, "analyst", on_step)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Answer one question with the SQL tool.")
    parser.add_argument("question")
    args = parser.parse_args(argv)
    load_dotenv()
    from shrink.agent.client import DatabricksToolChat

    runner = SqlRunner()
    login = "read-only service principal" if runner.read_only_login else "your own login"
    print(f"Warehouse {runner.warehouse_id}, running as {login}.")
    result = ask(
        args.question,
        runner,
        DatabricksToolChat(),
        on_step=lambda s: print(
            f"  round {s.round}: {s.kind:9} {s.tool_name or '':15} {s.reason or ''}"
            f"{' -> ' + s.result_summary if s.result_summary else ''}"
            + (f"\n      {s.arguments['query']}" if s.arguments and "query" in s.arguments else "")
        ),
    )
    print(to_json(result))


if __name__ == "__main__":
    main()
