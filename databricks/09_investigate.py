# Databricks notebook source
# MAGIC %md
# MAGIC # 09 Investigate: the investigator agent explains the day's top risks
# MAGIC
# MAGIC An **agent** is a language model working in a loop with tools: it asks for a query, reads
# MAGIC the result, decides what to check next, and stops when it can explain the loss. This
# MAGIC notebook runs the investigator (specs/agent.md, Part A) on up to 10 subjects:
# MAGIC
# MAGIC 1. the top 5 risk scores, which today come with no explanation, then
# MAGIC 2. every finding that is not about one product (warehouse, employee, route, dock).
# MAGIC
# MAGIC A subject with a finished investigation from the last 7 days is skipped, so a second run
# MAGIC on the same day starts nothing new. Each investigation saves its steps to Supabase as it
# MAGIC goes (`agent_steps`), then its case file (`investigations`).
# MAGIC
# MAGIC The agent reads Supabase, which `06_publish` has just refreshed, and the search index
# MAGIC that `08_build_index` has just rebuilt. Since T28 it can also write its own read-only SQL
# MAGIC against the full history here in Databricks (`run_sql`). The model is Llama 3.3 70B
# MAGIC on Databricks, reached with this workspace's own login.
# MAGIC
# MAGIC **How to run:** as the last task of `shrink-daily`, after `08_build_index`. By hand:
# MAGIC attach **Serverless** compute and **Run all**. The `mode` box at the top picks `team`
# MAGIC (the default since T38: six agents with a debate round, about 5 times the model calls)
# MAGIC or `single` (one investigator).

# COMMAND ----------

# MAGIC %pip install fastembed==0.9.1 sqlalchemy==2.1.8 "psycopg[binary]==3.2.13" --quiet

# COMMAND ----------

# MAGIC %pip install pgvector==0.5.1 python-dotenv==1.2.4 sqlglot==30.33.0 --quiet

# COMMAND ----------

# Start a fresh Python, so this run imports the project's code as it is on disk now. On current
# Databricks runtimes `%pip install` no longer restarts Python by itself, so without this a
# second "Run all" after a Git Pull would keep using the code it loaded before the Pull.
dbutils.library.restartPython()

# COMMAND ----------

# Python has just restarted, so everything is imported fresh from here on.
import os
import sys

repo_src = os.path.abspath(os.path.join(os.getcwd(), "..", "src"))
if repo_src not in sys.path:
    sys.path.insert(0, repo_src)

import pandas as pd
from sqlalchemy import func, select

from shrink.agent.batch import MAX_SUBJECTS, run_batch, select_subjects
from shrink.agent.client import DatabricksToolChat
from shrink.agent.investigate import default_embedder
from shrink.agent.sql import SqlRunner
from shrink.db.connection import make_engine
from shrink.db.models import AgentStep, Investigation

engine = make_engine(dbutils.secrets.get(scope="shrink-poc", key="supabase-db-url"))

# "team" = six agents that split the work and debate once (Part C, T29), the default since T38;
# "single" = one investigator per subject (Part A). A Job task can set this with a parameter
# named `mode`.
dbutils.widgets.dropdown("mode", "team", ["team", "single"])
MODE = dbutils.widgets.get("mode")
chat = DatabricksToolChat()  # inside Databricks, the login is found automatically
# The SQL tool (T28): lets the agent query the full history, not just the last 30 days. If the
# read-only service principal is set up (README A6), its login comes from the secret scope.
for key, name in (
    ("sql-reader-client-id", "SQL_READER_CLIENT_ID"),
    ("sql-reader-client-secret", "SQL_READER_CLIENT_SECRET"),
):
    try:
        os.environ[name] = dbutils.secrets.get(scope="shrink-poc", key=key)
    except Exception:
        pass  # not set up: queries run as the Job's own login, protected by the SQL check
sql_runner = SqlRunner()
print("SQL tool login:", "read-only service principal" if sql_runner.read_only_login else "own")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Investigate

# COMMAND ----------

items = run_batch(engine, chat, MAX_SUBJECTS, default_embedder, sql_runner=sql_runner, mode=MODE)

# Fixed column names, so the table has a shape even with no rows: Spark cannot display a table
# whose columns it cannot work out ("Can not infer schema from an empty dataset").
SUMMARY_COLUMNS = [
    "subject",
    "status",
    "pattern",
    "confidence",
    "rounds",
    "tool_calls",
    "seconds",
    "run_id",
]
summary = pd.DataFrame(
    [
        {
            "subject": f"{item.subject.type} {item.subject.id}",
            "status": item.status,
            "pattern": (item.result.result or {}).get("pattern") if item.result else None,
            "confidence": (item.result.result or {}).get("confidence") if item.result else None,
            "rounds": item.result.rounds if item.result else None,
            "tool_calls": item.result.tool_calls if item.result else None,
            "seconds": round(item.seconds),
            "run_id": item.run_id,
        }
        for item in items
    ],
    columns=SUMMARY_COLUMNS,
)
if items:
    display(summary)
else:
    print(
        "Nothing to investigate today: every subject was investigated in the last "
        "7 days. The checks below still run."
    )

# COMMAND ----------

# MAGIC %md
# MAGIC ## Check

# COMMAND ----------

run_ids = [item.run_id for item in items if item.run_id is not None]
with engine.connect() as connection:
    steps = dict(
        connection.execute(
            select(AgentStep.run_id, func.count())
            .where(AgentStep.run_id.in_(run_ids))
            .group_by(AgentStep.run_id)
        ).all()
    )
    cases = set(
        connection.scalars(select(Investigation.run_id).where(Investigation.run_id.in_(run_ids)))
    )
with_result = {item.run_id for item in items if item.result and item.result.result}
finished = {item.subject for item in items if item.status == "finished"}

checks = {
    f"at most {MAX_SUBJECTS} investigations ({len(items)})": len(items) <= MAX_SUBJECTS,
    "no investigation failed": all(item.status != "failed" for item in items),
    "every investigation saved its steps": all(steps.get(run_id, 0) > 0 for run_id in run_ids),
    f"every case file was saved ({len(with_result)})": with_result <= cases,
    # Unfinished ones may be tried again tomorrow; finished ones must not be.
    "a second run today would skip every finished subject": not finished
    & set(select_subjects(engine)),
}
for name, passed in checks.items():
    print(f"{'PASS' if passed else 'FAIL'}  {name}")
assert all(checks.values()), "The investigation batch did not finish cleanly; see FAIL lines."
