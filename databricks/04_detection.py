# Databricks notebook source
# MAGIC %md
# MAGIC # 04 Detection: where is stock being lost?
# MAGIC
# MAGIC Gold has a gap for every count, with counting noise mixed in. This notebook turns the gaps
# MAGIC into **findings**: one per warehouse and product that breaks either rule.
# MAGIC
# MAGIC | Rule | Fires when | Why noise cannot do it |
# MAGIC |---|---|---|
# MAGIC | `large_gap` | one count short by 5+ units | one count's noise is at most 4 |
# MAGIC | `repeated_gap` | 2+ short counts, 3+ units in total | noise never totals more than 2 |
# MAGIC
# MAGIC (Noise never totals more than 2 because a miscount reverses itself at the next count.)
# MAGIC
# MAGIC The rules are the tested function `shrink.pipeline.detection.find_gap_findings`. The
# MAGIC findings are saved to `gold_shrink_findings` and scored against the answer key.
# MAGIC
# MAGIC **How to run:** run `03_gold` first, then attach **Serverless** compute and **Run all**.

# COMMAND ----------

# Make the project's Python code in `src/` importable (see 01_bronze for why).
import os
import sys

repo_src = os.path.abspath(os.path.join(os.getcwd(), "..", "src"))
if repo_src not in sys.path:
    sys.path.insert(0, repo_src)

import json

import pandas as pd
from pyspark.sql import functions as F

from shrink.pipeline.answer_check import planted_losses, score_findings
from shrink.pipeline.config import VOLUME_PATH, table_name
from shrink.pipeline.detection import FINDINGS_SCHEMA, find_gap_findings

spark.conf.set("spark.sql.session.timeZone", "UTC")

# COMMAND ----------

# Gold is small enough (one row per product per day) to work on in pandas.
position = (
    spark.table(table_name("gold", "daily_position"))
    .select("warehouse_id", "product_id", "date", "gap_units", "gap_value", "last_count_at")
    .toPandas()
)
position["last_count_at"] = pd.to_datetime(position["last_count_at"])

findings = find_gap_findings(position)

(
    spark.createDataFrame(findings, schema=FINDINGS_SCHEMA)
    .write.mode("overwrite")
    .option("overwriteSchema", "true")
    .saveAsTable(table_name("gold", "shrink_findings"))
)
print(f"{table_name('gold', 'shrink_findings')}: {len(findings)} findings")
display(spark.table(table_name("gold", "shrink_findings")).orderBy(F.desc("gap_value")))

# COMMAND ----------

# MAGIC %md
# MAGIC ## Score against the answer key
# MAGIC
# MAGIC For the two scenarios that show up as gaps (S1 night theft, S4 bad receiving): how many of
# MAGIC the hit products were found, and what share of the lost units the findings cover. A
# MAGIC **false alarm** is a finding where nothing was planted.
# MAGIC
# MAGIC S2 (fake write-offs) and S3 (transfer leakage) leave no gap, so they cannot be found here;
# MAGIC T10 looks for them through patterns instead.

# COMMAND ----------

with open(f"{VOLUME_PATH}/answer_key/answer_key.json", encoding="utf-8") as handle:
    answer_key = json.load(handle)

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

scoreboard, summary = score_findings(findings, position, losses, answer_key)
print(
    f"{summary['findings']} findings, {summary['false_alarms']} false alarms "
    f"({summary['false_alarm_share']:.0%})"
)
display(scoreboard)
