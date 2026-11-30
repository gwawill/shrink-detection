# Databricks notebook source
# MAGIC %md
# MAGIC # 03 Gold: daily stock position and the shrink gap
# MAGIC
# MAGIC Gold turns the clean events into **one row per warehouse, per product, per business day**
# MAGIC (a business day runs from 05:00 to 05:00, so a night shift is not split in two). Each row
# MAGIC has the day's movements, the counted stock on count days, and the gap:
# MAGIC
# MAGIC ```
# MAGIC expected stock = what the books say (received - shipped - sold + returned, plus transfers
# MAGIC                  and adjustments), reset to the counted number after every count
# MAGIC gap            = expected stock - counted stock      (positive = stock is missing)
# MAGIC ```
# MAGIC
# MAGIC The calculation is the tested Python function `shrink.shared.position.daily_position`.
# MAGIC Spark hands it one warehouse-and-product group at a time (`applyInPandas`).
# MAGIC
# MAGIC **How to run:** run `01_bronze` and `02_silver` first, then attach **Serverless** compute
# MAGIC and **Run all**.

# COMMAND ----------

# Make the project's Python code in `src/` importable (see 01_bronze for why).
import os
import sys

repo_src = os.path.abspath(os.path.join(os.getcwd(), "..", "src"))
if repo_src not in sys.path:
    sys.path.insert(0, repo_src)

import pyspark.cloudpickle as cloudpickle

import shrink.shared.events
import shrink.shared.position
from shrink.pipeline.config import VOLUME_PATH, table_name
from shrink.shared.position import POSITION_SCHEMA, business_day, daily_position

# Spark runs our function on worker machines that do not have the `src/` folder. Asking Spark
# to pack these modules "by value" sends their code along with the job.
cloudpickle.register_pickle_by_value(shrink.shared.events)
cloudpickle.register_pickle_by_value(shrink.shared.position)

# Read and write times exactly as they are (the generator's times have no time zone).
spark.conf.set("spark.sql.session.timeZone", "UTC")

# COMMAND ----------

from pyspark.sql import functions as F

silver = spark.table(table_name("silver", "stock_events")).select(
    "event_id",
    "event_time",
    "event_type",
    "warehouse_id",
    "product_id",
    "quantity",
    "unit_price",
)

# Every product gets a row for every day up to the last business day in the data, even a
# slow seller with no events at the end.
through = business_day(silver.agg(F.max("event_time")).first()[0])


def position_for_one_product(events):
    return daily_position(events, through)


gold = silver.groupBy("warehouse_id", "product_id").applyInPandas(
    position_for_one_product, schema=POSITION_SCHEMA
)

(
    gold.write.mode("overwrite")
    .option("overwriteSchema", "true")
    .saveAsTable(table_name("gold", "daily_position"))
)
gold_table = spark.table(table_name("gold", "daily_position"))
print(f"{table_name('gold', 'daily_position')}: {gold_table.count():,} rows, through {through}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Where is stock going missing?
# MAGIC
# MAGIC Total gap per warehouse, in units and dollars. Positive means the shelf had less than the
# MAGIC books said.

# COMMAND ----------

display(
    gold_table.groupBy("warehouse_id")
    .agg(
        F.sum("gap_units").alias("gap_units"),
        F.round(F.sum("gap_value"), 2).alias("gap_value"),
        F.sum("counts").alias("counts"),
    )
    .orderBy(F.desc("gap_value"))
)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Check the gaps against the answer key
# MAGIC
# MAGIC Only two planted scenarios make the books disagree with the shelf: night theft (S1) and bad
# MAGIC receiving (S4). Everywhere else, gaps must be only small counting noise. At S1 and S4
# MAGIC places, the gaps must add up to the planted losses (within that noise).

# COMMAND ----------

import pandas as pd

from shrink.pipeline.answer_check import check_gaps, load_answer_key, planted_losses

# The answer key, plus the secret S5 key (T30) when it has been uploaded to `_hidden/`.
answer_key = load_answer_key(VOLUME_PATH)

s4_ids = [
    incident["event_id"]
    for scenario in answer_key["scenarios"]
    if scenario["scenario_id"] == "S4"
    for incident in scenario["incidents"]
]
s4_times = (
    spark.table(table_name("silver", "stock_events"))
    .where(F.col("event_id").isin(s4_ids))
    .select("event_id", "event_time")
    .toPandas()
)
losses = planted_losses(
    answer_key, dict(zip(s4_times["event_id"], s4_times["event_time"], strict=True))
)

position = gold_table.select("warehouse_id", "product_id", "gap_units", "last_count_at").toPandas()
position["last_count_at"] = pd.to_datetime(position["last_count_at"])

pairs = gold_table.select("warehouse_id", "product_id").distinct().count()
days = gold_table.select("date").distinct().count()
checks = {
    f"one row per warehouse, product and day ({pairs} x {days})": gold_table.count()
    == pairs * days
    == gold_table.select("warehouse_id", "product_id", "date").distinct().count(),
    **check_gaps(position, losses),
}
for name, passed in checks.items():
    print(f"{'PASS' if passed else 'FAIL'}  {name}")
assert all(checks.values()), "Gold does not match the answer key; see FAIL lines above."

# COMMAND ----------

# MAGIC %md
# MAGIC ## Weekly foot traffic next to each week's losses (T57)
# MAGIC
# MAGIC One row per warehouse and week: the foot traffic from Silver, plus the units and money
# MAGIC that warehouse's counts found missing that week. Detection (04) compares the night share
# MAGIC of visits inside and outside a finding's loss period, and the map (T58) shows the visits.

# COMMAND ----------

from shrink.pipeline.foot_traffic import weekly_view

foot = spark.table(table_name("silver", "foot_traffic")).toPandas()
foot.attrs.clear()
gaps = (
    gold_table.where(F.col("gap_units") > 0)
    .select("warehouse_id", "date", "gap_units", "gap_value")
    .toPandas()
)
gaps.attrs.clear()
weekly = weekly_view(foot, gaps)
(
    spark.createDataFrame(weekly)
    .write.mode("overwrite")
    .option("overwriteSchema", "true")
    .saveAsTable(table_name("gold", "foot_traffic"))
)
gold_foot = spark.table(table_name("gold", "foot_traffic"))
print(f"{table_name('gold', 'foot_traffic')}: {gold_foot.count():,} rows")
display(
    gold_foot.groupBy("warehouse_id")
    .agg(
        F.sum("visits").alias("visits"),
        F.round(F.avg("night_share"), 4).alias("average_night_share"),
        F.sum("loss_units").alias("loss_units"),
    )
    .orderBy("warehouse_id")
)

foot_checks = {
    "one row per warehouse and week": gold_foot.count()
    == gold_foot.select("warehouse_id", "week_start").distinct().count()
    == len(foot),
    "visit totals match Silver": int(weekly["visits"].sum()) == int(foot["visits"].sum()),
}
for name, passed in foot_checks.items():
    print(f"{'PASS' if passed else 'FAIL'}  {name}")
assert all(foot_checks.values()), "Gold foot traffic does not match Silver; see FAIL lines above."
