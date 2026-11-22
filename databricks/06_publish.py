# Databricks notebook source
# MAGIC %md
# MAGIC # 06 Publish: copy the finished results to Supabase
# MAGIC
# MAGIC The API and dashboard read from Supabase (an always-on Postgres database), not from
# MAGIC Databricks. This notebook copies four small tables across:
# MAGIC
# MAGIC | Databricks table | Supabase table |
# MAGIC |---|---|
# MAGIC | `gold_shrink_findings` | `findings` |
# MAGIC | `gold_risk_scores` | `risk_scores` |
# MAGIC | `gold_daily_position`, last 30 days | `recent_positions` |
# MAGIC | `silver_stock_events`, last 30 days, without sales | `recent_events` |
# MAGIC
# MAGIC The two "recent" tables are for the investigation agent (T25). It needs a slice of the
# MAGIC history to dig into, and reads only Supabase, so it never has to wake Databricks. "The
# MAGIC last 30 days" counts back from the newest event in Silver, not from today.
# MAGIC
# MAGIC Each run replaces all four Supabase tables in one transaction, so readers never see a
# MAGIC half-done mix. The Supabase address and password come from the Databricks secret scope
# MAGIC `shrink-poc`, so they never appear in code or git.
# MAGIC
# MAGIC **How to run:** run `04_detection` and `05_risk_model` first, then attach **Serverless**
# MAGIC compute and **Run all**.

# COMMAND ----------

# MAGIC %pip install sqlalchemy==2.1.8 "psycopg[binary]==3.2.13" pgvector==0.5.1 --quiet

# COMMAND ----------

# Installing libraries restarts Python, so the setup comes after the install.
import os
import sys
from datetime import timedelta

repo_src = os.path.abspath(os.path.join(os.getcwd(), "..", "src"))
if repo_src not in sys.path:
    sys.path.insert(0, repo_src)

from pyspark.sql import functions as F
from sqlalchemy import text

from shrink.db.connection import make_engine
from shrink.db.publish import (
    EVENT_FIELDS,
    FINDING_FIELDS,
    POSITION_FIELDS,
    RECENT_DAYS,
    RECENT_SKIPPED_EVENT_TYPES,
    RISK_FIELDS,
    publish,
)
from shrink.pipeline.config import table_name
from shrink.shared.position import business_day

spark.conf.set("spark.sql.session.timeZone", "UTC")
engine = make_engine(dbutils.secrets.get(scope="shrink-poc", key="supabase-db-url"))

# COMMAND ----------

# MAGIC %md
# MAGIC ## Can Databricks reach Supabase?
# MAGIC
# MAGIC Free Edition may block outgoing connections to some addresses. If this cell fails, nothing
# MAGIC is wrong with Supabase: we switch to publishing from the PC instead (plan section 2).

# COMMAND ----------

try:
    with engine.connect() as connection:
        version = connection.scalar(text("select version()"))
    print(f"Connected to Supabase: {version.split(',')[0]}")
except Exception as error:
    raise RuntimeError(
        "Databricks cannot reach Supabase. Send this error to Claude; we will publish from the "
        "PC instead."
    ) from error

# COMMAND ----------

# MAGIC %md
# MAGIC ## Publish and check

# COMMAND ----------

findings = spark.table(table_name("gold", "shrink_findings")).select(*FINDING_FIELDS).toPandas()
risk_scores = spark.table(table_name("gold", "risk_scores")).select(*RISK_FIELDS).toPandas()

# The recent slice: filtered in Spark, so only about 45,000 small rows are pulled across.
events = spark.table(table_name("silver", "stock_events"))
newest = events.agg(F.max("event_time")).first()[0]
events_from = newest - timedelta(days=RECENT_DAYS)
days_from = business_day(newest) - timedelta(days=RECENT_DAYS - 1)
recent_events = (
    events.where(F.col("event_time") > F.lit(events_from))
    .where(~F.col("event_type").isin(*RECENT_SKIPPED_EVENT_TYPES))
    .select(*EVENT_FIELDS)
    .toPandas()
)
recent_positions = (
    spark.table(table_name("gold", "daily_position"))
    .where(F.col("date") >= F.lit(days_from))
    .select(*POSITION_FIELDS)
    .toPandas()
)
print(f"Newest event {newest}: recent slice from {days_from} ({RECENT_DAYS} business days)")

counts = publish(engine, findings, risk_scores, recent_positions, recent_events)

expected = {
    "findings": len(findings),
    "risk_scores": len(risk_scores),
    "recent_positions": len(recent_positions),
    "recent_events": len(recent_events),
}
checks = {
    f"{table}: {counts[table]:,} in Supabase, {rows:,} in Databricks": counts[table] == rows
    for table, rows in expected.items()
}
checks[f"recent_events has no {', '.join(RECENT_SKIPPED_EVENT_TYPES)} events"] = not set(
    recent_events["event_type"]
) & set(RECENT_SKIPPED_EVENT_TYPES)
for name, passed in checks.items():
    print(f"{'PASS' if passed else 'FAIL'}  {name}")
assert all(checks.values()), "Supabase does not match Databricks; see FAIL lines above."
