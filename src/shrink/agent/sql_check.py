"""The SQL safety checks, on their own so anything can use them cheaply (NFR-13, NFR-17).

`check_sql` is layer 1 of the SQL tool's safety (see sql.py): one SELECT, allowed tables only,
no files. `check_rule` adds the discovery agent's rules for a rule (see discover.py): both date
placeholders, no ids, and only the tables that describe behaviour.

They live here, apart from the agents, because daily detection (04_detection) checks every
adopted rule again before running it (T41), and must not have to install the agents' heavier
packages (such as the search model) just to do that. This file only needs sqlglot.
"""

import re

import sqlglot
from sqlglot import exp

from shrink.pipeline.config import CATALOG, SCHEMA

MAX_ROWS = 50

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


# A rule may only read behaviour, never the outcome it is meant to predict. Reading the findings
# or the gaps would let a rule simply flag "places that lost stock" and score perfectly while
# discovering nothing (a real run tried exactly that).
RULE_TABLES = ("silver_stock_events", "bronze_products", "bronze_warehouses", "bronze_employees")
_ID_LITERAL = re.compile(r"^\s*(P\d{3}|EMP\d{3}|W\d{1,2}(-D\d{1,2})?)\s*$", re.IGNORECASE)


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
