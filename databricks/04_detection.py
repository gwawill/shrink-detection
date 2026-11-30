# Databricks notebook source
# MAGIC %md
# MAGIC # 04 Detection: where and how is stock being lost?
# MAGIC
# MAGIC **Where (T09).** Gold has a gap for every count, with counting noise mixed in. Two rules
# MAGIC turn the gaps into product-level findings:
# MAGIC
# MAGIC | Rule | Fires when | Why noise cannot do it |
# MAGIC |---|---|---|
# MAGIC | `large_gap` | one count short by 5+ units | one count's noise is at most 4 |
# MAGIC | `repeated_gap` | 2+ short counts, 3+ units in total | noise never totals more than 2 |
# MAGIC
# MAGIC **How (T10).** Four pattern checks explain the losses, including two kinds that leave no
# MAGIC gap at all:
# MAGIC
# MAGIC | Pattern | Looks for |
# MAGIC |---|---|
# MAGIC | `expensive_products` | a warehouse's losses concentrated on its most expensive items |
# MAGIC | `employee_writeoffs` | one employee writing off stock far more than colleagues |
# MAGIC | `transfer_mismatch` | transfers on one route arriving with fewer units than sent |
# MAGIC | `one_dock` | counts coming up short after deliveries at one dock |
# MAGIC
# MAGIC **Adopted rules (T41).** A manager can adopt one of the discovery agent's rules on the
# MAGIC dashboard. Each adopted rule runs here too, and the losses it explains are labelled
# MAGIC `discovered`.
# MAGIC
# MAGIC All findings go into `gold_shrink_findings`, then everything is scored against the answer
# MAGIC key. The logic is the tested code in `shrink.pipeline.detection`,
# MAGIC `shrink.pipeline.patterns` and `shrink.pipeline.adopted`.
# MAGIC
# MAGIC **How to run:** run `03_gold` first, then attach **Serverless** compute and **Run all**.

# COMMAND ----------

# MAGIC %md
# MAGIC Reading the adopted rules from Supabase needs SQLAlchemy, psycopg and pgvector (the
# MAGIC table definitions import it), and checking their SQL needs sqlglot.

# COMMAND ----------

# MAGIC %pip install sqlalchemy==2.1.8 "psycopg[binary]==3.2.13" pgvector==0.5.1 --quiet

# COMMAND ----------

# MAGIC %pip install sqlglot==30.33.0 --quiet

# COMMAND ----------

# `%pip install` no longer restarts Python by itself. Restart it, so this run imports the
# project's code as it is on disk now (and not a copy loaded before a Git Pull).
dbutils.library.restartPython()

# COMMAND ----------

# Make the project's Python code in `src/` importable (see 01_bronze for why).
import os
import sys

repo_src = os.path.abspath(os.path.join(os.getcwd(), "..", "src"))
if repo_src not in sys.path:
    sys.path.insert(0, repo_src)


import pandas as pd
from pyspark.sql import functions as F

from shrink.pipeline.answer_check import (
    load_answer_key,
    planted_losses,
    score_findings,
    visible_losses,
)
from shrink.pipeline.adopted import AdoptedRule, apply_adopted_rules
from shrink.pipeline.config import CATALOG, SCHEMA, VOLUME_PATH, table_name
from shrink.pipeline.detection import find_gap_findings
from shrink.pipeline.foot_traffic import add_foot_traffic_evidence
from shrink.pipeline.patterns import (
    ALL_FINDINGS_SCHEMA,
    build_findings,
    false_alarms,
    hidden_found_as_unexplained,
    scenario_matches,
)

spark.conf.set("spark.sql.session.timeZone", "UTC")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Load what the checks need
# MAGIC
# MAGIC Everything here is small enough to work on in pandas: Gold has one row per product per
# MAGIC day, and the pattern checks only need a few kinds of events (not the sales).

# COMMAND ----------

position = (
    spark.table(table_name("gold", "daily_position"))
    .select("warehouse_id", "product_id", "date", "gap_units", "gap_value", "last_count_at")
    .toPandas()
)
position["last_count_at"] = pd.to_datetime(position["last_count_at"])

silver = spark.table(table_name("silver", "stock_events"))
events = (
    silver.where(
        F.col("event_type").isin(
            "adjusted", "transferred_out", "transferred_in", "received", "counted"
        )
    )
    .select(
        "event_id",
        "event_time",
        "event_type",
        "warehouse_id",
        "product_id",
        "quantity",
        "employee_id",
        "dock_id",
        "transfer_id",
        "unit_price",
    )
    .toPandas()
)
events["event_time"] = pd.to_datetime(events["event_time"])

products = silver.select("product_id", "unit_price").distinct().toPandas()
employees = (
    spark.table(table_name("bronze", "employees"))
    .select("employee_id", "warehouse_id")
    .dropDuplicates(["employee_id"])
    .toPandas()
)
print(f"{len(position):,} Gold rows, {len(events):,} events, {len(employees)} employees")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Find, explain and save

# COMMAND ----------

gap_findings = find_gap_findings(position)
findings = build_findings(gap_findings, events, position, products, employees)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Run the adopted rules (T41)
# MAGIC
# MAGIC Each adopted rule is one SELECT that returns the places it flags. It is checked again
# MAGIC with the same safety check as when it was proposed, then run on the whole history, with
# MAGIC `:start_date` and `:end_date` set to the first day and the day after the last.

# COMMAND ----------

from datetime import timedelta

from sqlalchemy import select

from shrink.agent.sql_check import check_rule
from shrink.db.connection import make_engine
from shrink.db.models import CandidateCheck

supabase = make_engine(dbutils.secrets.get(scope="shrink-poc", key="supabase-db-url"))
with supabase.connect() as connection:
    adopted = (
        connection.execute(
            select(CandidateCheck.__table__)
            .where(CandidateCheck.status == "adopted")
            .order_by(CandidateCheck.check_id)
        )
        .mappings()
        .all()
    )

spark.sql(f"USE {CATALOG}.{SCHEMA}")  # rules name their tables without catalog and schema
# Plain dates, so Spark passes them as DATE values, as the discovery agent's backtests did.
period = {
    "start_date": pd.Timestamp(position["date"].min()).date(),
    "end_date": pd.Timestamp(position["date"].max()).date() + timedelta(days=1),
}
rules, rule_problems = [], {}
for row in adopted:
    try:
        flags = spark.sql(check_rule(row["sql"]), args=period).select("warehouse_id", "product_id")
        flagged = {(r.warehouse_id, r.product_id) for r in flags.distinct().collect()}
        rules.append(AdoptedRule(row["check_id"], row["name"], row["hypothesis"], flagged))
        print(f"rule {row['check_id']} ({row['name']}): {len(flagged)} place(s) flagged")
    except Exception as error:  # an unsafe or broken rule is skipped, and fails the checks
        rule_problems[row["check_id"]] = f"{type(error).__name__}: {error}"[:300]
        print(f"rule {row['check_id']} ({row['name']}) skipped: {rule_problems[row['check_id']]}")
if not adopted:
    print("No adopted rules.")
findings = apply_adopted_rules(findings, rules)

# T57: the night-theft finding cites the weekly foot traffic when it supports it (night visits
# made up more of all visits in the weeks of the losses than in other weeks). Without the Gold
# foot-traffic table (03_gold not run since T57), findings stay as they are.
foot_table = table_name("gold", "foot_traffic")
foot_weekly = spark.table(foot_table).toPandas() if spark.catalog.tableExists(foot_table) else None
if foot_weekly is not None:
    foot_weekly.attrs.clear()
findings = add_foot_traffic_evidence(findings, foot_weekly)

# COMMAND ----------

(
    spark.createDataFrame(findings, schema=ALL_FINDINGS_SCHEMA)
    .write.mode("overwrite")
    .option("overwriteSchema", "true")
    .saveAsTable(table_name("gold", "shrink_findings"))
)
print(f"{table_name('gold', 'shrink_findings')}: {len(findings)} findings")
display(
    spark.table(table_name("gold", "shrink_findings"))
    .where(F.col("level") != "product")
    .select("finding_id", "pattern", "rules", "events", "units", "value", "evidence")
)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Score against the answer key
# MAGIC
# MAGIC **T09:** for the two scenarios that show up as gaps (S1 theft, S4 bad receiving), how many
# MAGIC hit products were found. **T10 (SC-2):** every scenario must be found with the right
# MAGIC pattern, and under 10% of all findings may be false alarms.

# COMMAND ----------

# The answer key, plus the secret S5 key (T30) when it has been uploaded to `_hidden/`.
answer_key = load_answer_key(VOLUME_PATH)

s4_ids = [
    incident["event_id"]
    for scenario in answer_key["scenarios"]
    if scenario["scenario_id"] == "S4"
    for incident in scenario["incidents"]
]
s4_times = events[events["event_id"].isin(s4_ids)]
losses = planted_losses(
    answer_key, dict(zip(s4_times["event_id"], s4_times["event_time"], strict=True))
)

scoreboard, summary = score_findings(gap_findings, position, losses, answer_key)
print(
    f"T09 product findings: {summary['findings']}, false alarms {summary['false_alarms']} "
    f"({summary['false_alarm_share']:.0%})"
)
display(scoreboard)

# COMMAND ----------

matches = scenario_matches(findings, answer_key)
wrong = false_alarms(findings, answer_key, set(visible_losses(position, losses).index))
share = len(wrong) / len(findings) if len(findings) else 0.0
labels = {
    "S1": "expensive_products",
    "S2": "employee_writeoffs",
    "S3": "transfer_mismatch",
    "S4": "one_dock",
}

checks = {
    **{f"{sid} found as {labels[sid]}": found for sid, found in matches.items()},
    f"false alarms under 10% ({len(wrong)} of {len(findings)} = {share:.0%})": share < 0.10,
    **{f"adopted rule {cid} ran ({problem})": False for cid, problem in rule_problems.items()},
}
# T57: the night-theft finding (S1) cites the foot traffic, once Gold has it.
if foot_weekly is not None:
    night = findings[
        (findings["level"] == "warehouse") & (findings["pattern"] == "expensive_products")
    ]
    checks["S1's finding cites the night share of foot traffic"] = bool(
        night["evidence"].str.contains("foot traffic: night visits").any()
    )
# The secret scenario (T30, T54): no built-in rule knows truck over-loading, so its products
# should be flagged as "unexplained" (where the discovery agent starts looking), or
# "discovered" once an adopted rule catches them (T41).
hidden_hit, hidden_found = hidden_found_as_unexplained(
    findings, answer_key, set(visible_losses(position, losses).index)
)
if hidden_hit:
    checks[f"S5 products flagged as unexplained or discovered ({hidden_found} of {hidden_hit})"] = (
        hidden_found >= hidden_hit / 2
    )
for name, passed in checks.items():
    print(f"{'PASS' if passed else 'FAIL'}  {name}")
if len(wrong):
    display(wrong)
assert all(checks.values()), "Detection does not meet SC-2; see FAIL lines above."
