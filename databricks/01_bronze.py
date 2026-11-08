# Databricks notebook source
# MAGIC %md
# MAGIC # 01 Bronze: load raw files into Delta tables
# MAGIC
# MAGIC Bronze keeps the data **exactly as it arrived**. Each raw table's files in the Volume are
# MAGIC copied into a Bronze Delta table, with three extra columns added:
# MAGIC
# MAGIC | Column | Meaning |
# MAGIC |---|---|
# MAGIC | `_source_file` | which file in the Volume the row came from |
# MAGIC | `_source_modified_at` | when that file was last changed (a re-upload changes it) |
# MAGIC | `_loaded_at` | when this notebook loaded the row |
# MAGIC
# MAGIC **Only new files are loaded.** Auto Loader remembers which files it has already loaded
# MAGIC (in a checkpoint folder), so running this notebook again adds nothing unless a file is new
# MAGIC or has been replaced. A replaced file (same name, new content after re-generating the data)
# MAGIC is loaded again in full; Silver later keeps only the newest version of each file.
# MAGIC
# MAGIC **How to run:** pull the latest code in the Git folder, attach **Serverless** compute,
# MAGIC then **Run all**.

# COMMAND ----------

# Make the project's Python code in `src/` importable. In a Git folder, the notebook runs from
# its own folder (`databricks/`), so `src/` is one level up.
import os
import sys

repo_src = os.path.abspath(os.path.join(os.getcwd(), "..", "src"))
if repo_src not in sys.path:
    sys.path.insert(0, repo_src)

from shrink.pipeline.config import RAW_TABLES, checkpoint_dir, source_dir, table_name

print(f"Using project code from {repo_src}")

# COMMAND ----------

from pyspark.sql import functions as F


def row_count(full_name: str) -> int:
    return spark.table(full_name).count() if spark.catalog.tableExists(full_name) else 0


def load_bronze(name: str) -> int:
    """Load every new or replaced file for one raw table. Returns the number of rows added."""
    target = table_name("bronze", name)
    before = row_count(target)
    checkpoint = checkpoint_dir("bronze", name)
    stream = (
        spark.readStream.format("cloudFiles")  # cloudFiles = Auto Loader
        .option("cloudFiles.format", "parquet")
        .option("cloudFiles.schemaLocation", checkpoint)  # where it remembers the columns
        .option("cloudFiles.allowOverwrites", "true")  # reload a file if it is replaced
        .load(source_dir(name))
        .select(
            "*",
            F.col("_metadata.file_path").alias("_source_file"),
            F.col("_metadata.file_modification_time").alias("_source_modified_at"),
            F.current_timestamp().alias("_loaded_at"),
        )
    )
    query = (
        stream.writeStream.option("checkpointLocation", checkpoint)
        # Load everything that is waiting, then stop. (Free Edition runs streams in short bursts.)
        .trigger(availableNow=True)
        .toTable(target)
    )
    query.awaitTermination()
    # Count the table before and after, rather than trusting the stream's progress report
    # (on Serverless compute some of its numbers can come back empty).
    return row_count(target) - before


added = {name: load_bronze(name) for name in RAW_TABLES}
for name, rows in added.items():
    print(f"{table_name('bronze', name):<45} {rows:>10,} rows added this run")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Live events from Kafka (T14)
# MAGIC
# MAGIC The live stock events arrive in the Kafka topic `stock-events` on Aiven. This reads every
# MAGIC message not loaded yet into `bronze_live_events`. Each message's JSON is unpacked into the
# MAGIC usual event columns, and `_source_file` records where it came from
# MAGIC (`kafka:stock-events/<partition>/<offset>`), so every message can be traced back.
# MAGIC
# MAGIC The live events are kept in their own table for now; Silver keeps using the history only.

# COMMAND ----------

from shrink.pipeline.config import KAFKA_TOPIC
from shrink.pipeline.kafka import LIVE_EVENT_SCHEMA, SECRET_SCOPE, kafka_options

live_target = table_name("bronze", "live_events")
live_before = row_count(live_target)
live_stream = (
    spark.readStream.format("kafka")
    .options(**kafka_options(lambda key: dbutils.secrets.get(SECRET_SCOPE, key)))
    .option("startingOffsets", "earliest")  # the very first run starts at the first message
    .load()
    .select(
        F.from_json(F.col("value").cast("string"), LIVE_EVENT_SCHEMA).alias("event"),
        F.concat_ws("/", F.lit(f"kafka:{KAFKA_TOPIC}"), "partition", "offset").alias(
            "_source_file"
        ),
        F.col("timestamp").alias("_source_modified_at"),
    )
    .select(
        "event.*", "_source_file", "_source_modified_at", F.current_timestamp().alias("_loaded_at")
    )
)
(
    live_stream.writeStream.option("checkpointLocation", checkpoint_dir("bronze", "live_events"))
    .trigger(availableNow=True)
    .toTable(live_target)
    .awaitTermination()
)
live_added = row_count(live_target) - live_before
print(f"{live_target:<45} {live_added:>10,} rows added this run")
display(
    spark.table(live_target).agg(
        F.count("*").alias("live_events"),
        F.min("event_id").alias("first_event"),
        F.max("event_id").alias("last_event"),
        F.max("_loaded_at").alias("last_loaded_at"),
    )
)

# COMMAND ----------

# MAGIC %md
# MAGIC ## What is in Bronze now
# MAGIC
# MAGIC One row per table and source file. After the first run every table has rows; after a second
# MAGIC run with no new uploads, the numbers stay the same.

# COMMAND ----------

summary = None
for name in RAW_TABLES:
    part = (
        spark.table(table_name("bronze", name))
        .groupBy("_source_file", "_source_modified_at")
        .agg(F.count("*").alias("rows"), F.max("_loaded_at").alias("last_loaded_at"))
        .withColumn("table", F.lit(table_name("bronze", name)))
    )
    summary = part if summary is None else summary.unionByName(part)

display(summary.select("table", "rows", "_source_file", "_source_modified_at", "last_loaded_at"))
