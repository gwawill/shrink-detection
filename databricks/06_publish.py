# Databricks notebook source
# MAGIC %md
# MAGIC # 06 Publish: copy the finished results to Supabase
# MAGIC
# MAGIC The API and dashboard read from Supabase (an always-on Postgres database), not from
# MAGIC Databricks. This notebook copies six small tables across:
# MAGIC
# MAGIC | Databricks table | Supabase table |
# MAGIC |---|---|
# MAGIC | `gold_shrink_findings` | `findings` |
# MAGIC | `gold_risk_scores` | `risk_scores` |
# MAGIC | `gold_daily_position`, last 30 days | `recent_positions` |
# MAGIC | `silver_stock_events`, last 30 days, without sales | `recent_events` |
# MAGIC | `bronze_products`, newest version (T45) | `products` |
# MAGIC | `bronze_warehouses`, newest version (T45) | `warehouses` |
# MAGIC
# MAGIC The last two give the dashboard a name for every product and warehouse id.
# MAGIC
# MAGIC The two "recent" tables are for the investigation agent (T25). It needs a slice of the
# MAGIC history to dig into, and reads only Supabase, so it never has to wake Databricks. "The
# MAGIC last 30 days" counts back from the newest event in Silver, not from today.
# MAGIC
# MAGIC Each run replaces all six Supabase tables in one transaction, so readers never see a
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
    PRODUCT_FIELDS,
    RECENT_DAYS,
    RECENT_SKIPPED_EVENT_TYPES,
    RISK_FIELDS,
    SITE_ACTIVITY_FIELDS,
    WAREHOUSE_FIELDS,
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


def newest_rows(name, fields):
    """T45: the rows of the newest upload of a Bronze reference table, one per id. Bronze keeps
    every uploaded version (with its file time), so take the newest file time only. A column
    the data does not have yet (style_code, before T43's data) is published as empty."""
    bronze = spark.table(table_name("bronze", name))
    latest = bronze.agg(F.max("_source_modified_at")).first()[0]
    rows = bronze.where(F.col("_source_modified_at") == F.lit(latest))
    columns = [F.col(f) if f in rows.columns else F.lit(None).alias(f) for f in fields]
    return rows.select(*columns).dropDuplicates([fields[0]]).toPandas()


products = newest_rows("products", PRODUCT_FIELDS)
warehouses = newest_rows("warehouses", WAREHOUSE_FIELDS)

# T60: weekly site activity, for ranking warehouses on the map. Gold has it once 03_gold has
# run since T57; without it, the Supabase table is left as it is. Since F1 it also carries each
# warehouse-week's loss (loss_units, loss_value), which the dashboard draws its trends from;
# run `uv run alembic upgrade head` on the PC first, so Supabase has those columns.
activity_table = table_name("gold", "foot_traffic")
site_activity = (
    spark.table(activity_table).select(*SITE_ACTIVITY_FIELDS).toPandas()
    if spark.catalog.tableExists(activity_table)
    else None
)

counts = publish(
    engine,
    findings,
    risk_scores,
    recent_positions,
    recent_events,
    products,
    warehouses,
    site_activity,
)

expected = {
    "findings": len(findings),
    "risk_scores": len(risk_scores),
    "recent_positions": len(recent_positions),
    "recent_events": len(recent_events),
    "products": len(products),
    "warehouses": len(warehouses),
}
if site_activity is not None:
    expected["site_activity"] = len(site_activity)
checks = {
    f"{table}: {counts[table]:,} in Supabase, {rows:,} in Databricks": counts[table] == rows
    for table, rows in expected.items()
}
checks[f"recent_events has no {', '.join(RECENT_SKIPPED_EVENT_TYPES)} events"] = not set(
    recent_events["event_type"]
) & set(RECENT_SKIPPED_EVENT_TYPES)

# SC-23: every id the dashboard shows has a name.
shown_products = set(findings["product_id"].dropna()) | set(risk_scores["product_id"])
shown_warehouses = set(findings["warehouse_id"].dropna()) | set(risk_scores["warehouse_id"])
missing_products = shown_products - set(products["product_id"])
missing_warehouses = shown_warehouses - set(warehouses["warehouse_id"])
checks[
    f"every product id has a name (missing: {sorted(missing_products)[:5]})"
] = not missing_products
checks[
    f"every warehouse id has a name (missing: {sorted(missing_warehouses)})"
] = not missing_warehouses

# SC-24 (T51): every warehouse has a place on the map.
unplaced = sorted(warehouses.loc[warehouses["latitude"].isna(), "warehouse_id"])
checks[f"every warehouse has a location (missing: {unplaced})"] = not unplaced
print(f"Example names: {products['name'].head(3).tolist()}, {warehouses['name'].head(2).tolist()}")

for name, passed in checks.items():
    print(f"{'PASS' if passed else 'FAIL'}  {name}")
assert all(checks.values()), "Supabase does not match Databricks; see FAIL lines above."
