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
