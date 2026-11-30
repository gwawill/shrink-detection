# Databricks notebook source
# MAGIC %md
# MAGIC # 02 Silver: clean the stock events
# MAGIC
# MAGIC Bronze is a faithful copy, so it keeps every mistake the source system made. Silver cleans
# MAGIC it up and merges the two places stock events come from:
# MAGIC
# MAGIC - `bronze_stock_events`: the history, uploaded as files.
# MAGIC - `bronze_live_events`: the live days, read from Kafka. Live events go through exactly the
# MAGIC   same checks, so after Silver nobody needs to know which way an event arrived.
# MAGIC
# MAGIC The cleaning has four steps:
# MAGIC
# MAGIC 1. **Newest file version only.** If a file was re-uploaded, Bronze holds both versions;
# MAGIC    Silver uses only the newest. (This applies to the history files; every Kafka message is
# MAGIC    its own source.)
# MAGIC 2. **Broken rows go to quarantine.** A row with a missing or nonsense value is moved to
# MAGIC    `silver_quarantine` with a reason, instead of being silently dropped.
# MAGIC 3. **Duplicates are removed.** An event sent twice is kept once. This also covers live
# MAGIC    events sent to Kafka again (for example with `produce --from-start`).
# MAGIC 4. **Details are joined in.** Each event gets its product's name, category and price, and
# MAGIC    its warehouse's name and city.
# MAGIC
# MAGIC Both Silver tables are rebuilt from Bronze on every run, so running it twice gives the same
# MAGIC result. The last cell checks the result against the data-quality key from the generator.
# MAGIC
# MAGIC **How to run:** run `01_bronze` first, then attach **Serverless** compute and **Run all**.

# COMMAND ----------

# Make the project's Python code in `src/` importable (see 01_bronze for why).
import os
import sys

repo_src = os.path.abspath(os.path.join(os.getcwd(), "..", "src"))
if repo_src not in sys.path:
    sys.path.insert(0, repo_src)

# COMMAND ----------
from pyspark.sql import Window
from pyspark.sql import functions as F

from shrink.pipeline.config import VOLUME_PATH, table_name
from shrink.pipeline.quality import REASONS
from shrink.shared.events import EVENT_TYPES

# Read and write times exactly as they are (the generator's times have no time zone).
spark.conf.set("spark.sql.session.timeZone", "UTC")


def newest_version(bronze):
    """Keep only rows that came from the newest version of each source file."""
    per_file = Window.partitionBy("_source_file")
    return (
        bronze.withColumn("_newest", F.max("_source_modified_at").over(per_file))
        .where(F.col("_source_modified_at") == F.col("_newest"))
        .drop("_newest")
    )


products = (
    newest_version(spark.table(table_name("bronze", "products")))
    .dropDuplicates(["product_id"])
    .select("product_id", F.col("name").alias("product_name"), "category", "unit_price")
)
warehouses = (
    newest_version(spark.table(table_name("bronze", "warehouses")))
    .dropDuplicates(["warehouse_id"])
    .select("warehouse_id", F.col("name").alias("warehouse_name"), "city")
)


def typed(bronze):
    """Fix the types: say exactly what each column must be, instead of trusting the source."""
    return bronze.select(
        F.col("event_id").cast("string"),
        F.col("event_time").cast("timestamp"),
        F.col("event_type").cast("string"),
        F.col("warehouse_id").cast("string"),
        F.col("product_id").cast("string"),
        F.col("quantity").cast("int"),
        F.col("employee_id").cast("string"),
        F.col("shift").cast("string"),
        F.col("dock_id").cast("string"),
        F.col("transfer_id").cast("string"),
        "_source_file",
        "_loaded_at",
    )


history = typed(newest_version(spark.table(table_name("bronze", "stock_events"))))

# The live table exists once 01_bronze has read Kafka. Without it, Silver is history only.
live_table = table_name("bronze", "live_events")
live = typed(spark.table(live_table)) if spark.catalog.tableExists(live_table) else history.limit(0)

# `unionByName` stacks the two tables, matching columns by name rather than by position.
# A live row is recognisable by its source, which 01_bronze writes as "kafka:<topic>/...".
events = history.unionByName(live)
is_live = F.col("_source_file").startswith("kafka:")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Check every row
# MAGIC
# MAGIC The rules are checked in a fixed order, and a broken row gets the reason of the **first**
# MAGIC rule it fails. The order and the reason names come from `shrink.pipeline.quality`, which
# MAGIC the local tests also use.

# COMMAND ----------

# Look up each event's product and warehouse in the reference tables. A "left" join keeps every
# event; if there is no match, the looked-up column is empty (null).
checked = events.join(
    products.select(F.col("product_id").alias("known_product")),
    F.col("product_id") == F.col("known_product"),
    "left",
).join(
    warehouses.select(F.col("warehouse_id").alias("known_warehouse")),
    F.col("warehouse_id") == F.col("known_warehouse"),
    "left",
)

quantity_ok = (
    F.when(F.col("event_type") == "counted", F.col("quantity") >= 0)
    .when(F.col("event_type") == "adjusted", F.col("quantity") != 0)
    .otherwise(F.col("quantity") > 0)
)


def is_false(condition):
    """True when the condition is false OR unknown (null). Spark treats null as 'not true'."""
    return ~F.coalesce(condition, F.lit(False))


RULES = [
    ("missing_event_time", F.col("event_time").isNull()),
    ("unknown_event_type", is_false(F.col("event_type").isin(*EVENT_TYPES))),
    ("missing_product", F.col("product_id").isNull()),
    ("unknown_product", F.col("known_product").isNull()),
    ("unknown_warehouse", F.col("known_warehouse").isNull()),
    ("bad_quantity", is_false(quantity_ok)),
]
assert [name for name, _ in RULES] == list(REASONS), "Rules must match shrink.pipeline.quality"

reason = F.lit(None).cast("string")
for name, failed in reversed(RULES):  # build "first failing rule wins" from the end
    reason = F.when(failed, F.lit(name)).otherwise(reason)

checked = checked.withColumn("reason", reason).drop("known_product", "known_warehouse")

# COMMAND ----------

event_columns = [
    "event_id",
    "event_time",
    "event_type",
    "warehouse_id",
    "product_id",
    "quantity",
    "employee_id",
    "shift",
    "dock_id",
    "transfer_id",
]

quarantine = checked.where(F.col("reason").isNotNull()).select(
    *event_columns,
    "reason",
    "_source_file",
    "_loaded_at",
    F.current_timestamp().alias("_quarantined_at"),
)

# Remove duplicates: number the copies of each event id, keep copy number 1.
copies = Window.partitionBy("event_id").orderBy(F.col("_loaded_at").desc(), "_source_file")
good = (
    checked.where(F.col("reason").isNull())
    .withColumn("_copy", F.row_number().over(copies))
    .where(F.col("_copy") == 1)
    .drop("_copy", "reason")
)

silver = (
    good.join(products, "product_id", "left")
    .join(warehouses, "warehouse_id", "left")
    .select(
        "event_id",
        "event_time",
        "event_type",
        "warehouse_id",
        "warehouse_name",
        "city",
        "product_id",
        "product_name",
        "category",
        "unit_price",
        "quantity",
        "employee_id",
        "shift",
        "dock_id",
        "transfer_id",
        "_source_file",
        "_loaded_at",
    )
)


def rebuild(df, name):
    (
        df.write.mode("overwrite")
        .option("overwriteSchema", "true")  # allow the columns to change between versions
        .saveAsTable(table_name("silver", name))
    )


for name, df in [("stock_events", silver), ("quarantine", quarantine)]:
    rebuild(df, name)
    rows = spark.table(table_name("silver", name)).count()
    print(f"{table_name('silver', name):<40} {rows:>10,} rows")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Weekly foot traffic (T57)
# MAGIC
# MAGIC One row per warehouse and week: estimated visits and the share of them in the day,
# MAGIC evening and night. The table is tiny (a few hundred rows), so it is cleaned in plain
# MAGIC Python with the same rules the tests use (`shrink.pipeline.foot_traffic`): right types,
# MAGIC one row per warehouse-week, and shares that add up to 1.

# COMMAND ----------

from shrink.pipeline.foot_traffic import clean_foot_traffic

foot_raw = newest_version(spark.table(table_name("bronze", "foot_traffic"))).toPandas()
foot_raw.attrs.clear()  # Databricks' hidden run statistics; not needed, and they upset Spark
foot_clean, foot_dropped = clean_foot_traffic(foot_raw)
rebuild(spark.createDataFrame(foot_clean), "foot_traffic")
print(
    f"{table_name('silver', 'foot_traffic'):<40} {len(foot_clean):>10,} rows "
    f"({foot_dropped} broken rows dropped)"
)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Check the result against the data-quality key
# MAGIC
# MAGIC The generator wrote `data_quality_key.json`, which lists every duplicate and broken row it
# MAGIC added on purpose to the history. This cell proves Silver handled each one, and that every
# MAGIC live event read from Kafka arrived in Silver exactly once, after the history ends. (If the
# MAGIC times were read in the wrong time zone, the live events would overlap the history.)

# COMMAND ----------

import json

with open(f"{VOLUME_PATH}/data_quality_key/data_quality_key.json", encoding="utf-8") as handle:
    key = json.load(handle)

silver_table = spark.table(table_name("silver", "stock_events"))
quarantine_table = spark.table(table_name("silver", "quarantine"))

# The data-quality key describes the history files only; live events are planted clean.
quarantined = {
    row["event_id"]: row["reason"]
    for row in quarantine_table.where(~is_live).select("event_id", "reason").collect()
}
expected = {row["event_id"]: row["reason"] for row in key["broken_rows"]}
live_quarantined = quarantine_table.where(is_live).count()

silver_rows = silver_table.count()
silver_live = silver_table.where(is_live).count()
silver_history = silver_rows - silver_live
live_sent = live.select("event_id").distinct().count()  # different events read from Kafka
times = silver_table.groupBy(is_live.alias("live")).agg(
    F.min("event_time").alias("first"), F.max("event_time").alias("last")
)
span = {row["live"]: row for row in times.collect()}
missing_details = silver_table.where(
    F.col("unit_price").isNull() | F.col("warehouse_name").isNull()
).count()

live_once = silver_live == live_sent and live_quarantined == 0
live_after_history = True not in span or span[True]["first"] > span[False]["last"]

print(f"Silver events: {silver_history:,} from history + {silver_live:,} live = {silver_rows:,}")
checks = {
    "every broken history row is quarantined, with the right reason": quarantined == expected,
    "no duplicate event ids in Silver": silver_rows
    == silver_table.select("event_id").distinct().count(),
    f"Silver has exactly the {key['clean_events']:,} real history events": silver_history
    == key["clean_events"],
    f"Silver has every live event from Kafka exactly once ({live_sent:,})": live_once,
    "live events start after the history ends": live_after_history,
    "every Silver row has product and warehouse details": missing_details == 0,
}
for name, passed in checks.items():
    print(f"{'PASS' if passed else 'FAIL'}  {name}")
assert all(checks.values()), "Silver does not match the data-quality key; see FAIL lines above."

display(spark.table(table_name("silver", "quarantine")).groupBy("reason").count().orderBy("reason"))
