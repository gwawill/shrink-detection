# Databricks notebook source
# MAGIC %md
# MAGIC # 05 Risk model: where will stock be lost next?
# MAGIC
# MAGIC Detection looks backwards. This model looks forward: it gives every warehouse and product
# MAGIC a **risk score** from 0 to 1, the chance it comes up short by 3+ units in the next 30 days.
# MAGIC
# MAGIC 1. **Training rows:** a snapshot every 30 days. Features use only what was known on the
# MAGIC    snapshot day; the label is what happened in the 30 days after it.
# MAGIC 2. **Honest test:** train on the earlier snapshots, test on the last one.
# MAGIC 3. **Measure:** of the 20 highest-risk products, how many really came up short, compared
# MAGIC    with picking 20 at random.
# MAGIC 4. **MLflow:** the run (settings and scores) is recorded, the model is registered in Unity
# MAGIC    Catalog, and it becomes the `champion` if it is at least as good as the current one.
# MAGIC 5. **Scores:** the champion scores every product as of the last day (`gold_risk_scores`).
# MAGIC
# MAGIC **How to run:** run `03_gold` first, then attach **Serverless** compute and **Run all**.

# COMMAND ----------

# MAGIC %md
# MAGIC LightGBM is not part of Databricks' standard environment, so the next cell installs it
# MAGIC for this notebook. Installing restarts Python, which is why the setup comes after it.

# COMMAND ----------

# MAGIC %pip install lightgbm==4.7.0 --quiet

# COMMAND ----------

# Installing a library restarts Python, so this cell comes after the install.
import os
import sys

repo_src = os.path.abspath(os.path.join(os.getcwd(), "..", "src"))
if repo_src not in sys.path:
    sys.path.insert(0, repo_src)

from datetime import datetime, UTC

import mlflow
from mlflow.models import infer_signature
from mlflow.tracking import MlflowClient

from shrink.pipeline.config import MODEL_NAME, SERVING_SNAPSHOT_PATH, table_name
from shrink.pipeline.features import (
    FEATURES,
    HORIZON_DAYS,
    LABEL_MIN_UNITS,
    RISING,
    SNAPSHOT_EVERY_DAYS,
    features_at,
    serving_snapshot,
    training_table,
)
from shrink.pipeline.model import (
    MODEL_PARAMS,
    TOP_K,
    evaluate,
    replaces_champion,
    risk_scores,
    time_split,
    train,
)

spark.conf.set("spark.sql.session.timeZone", "UTC")
mlflow.set_registry_uri("databricks-uc")  # register models in Unity Catalog

# Record runs in a named experiment in our own user folder. Without this, MLflow uses the
# notebook's hidden default experiment, which disappears with the notebook (for example when the
# Git folder is re-created) and then breaks every run with "experiment ... is deleted".
# set_experiment creates the experiment the first time and reuses it afterwards.
me = spark.sql("SELECT current_user()").first()[0]
mlflow.set_experiment(f"/Users/{me}/shrink-risk-model")

# COMMAND ----------

position = (
    spark.table(table_name("gold", "daily_position"))
    .select(
        "warehouse_id",
        "product_id",
        "date",
        "gap_units",
        "counts",
        "adjusted",
        "received",
        "sold",
        "unit_price",
        "expected_end_of_day",
    )
    .toPandas()
)
# Databricks attaches hidden run statistics to the pandas table (its `attrs`). pandas would try to
# save them into Parquet files as JSON and fail, so drop them; we do not need them.
position.attrs.clear()

table = training_table(position)
train_rows, test_rows = time_split(table)
print(f"{len(train_rows):,} training rows, {len(test_rows):,} test rows")
display(
    spark.createDataFrame(
        table.groupby("snapshot_date")["label"].agg(rows="size", shrink="sum").reset_index()
    )
)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Train, test and record the run in MLflow

# COMMAND ----------

with mlflow.start_run(run_name="lightgbm_risk_model") as run:
    model = train(train_rows)
    result = evaluate(model, test_rows)

    mlflow.log_params(MODEL_PARAMS)
    mlflow.log_params(
        {
            "features": ",".join(FEATURES),
            "rising_features": ",".join(RISING),  # monotone: can only raise the risk
            "snapshot_every_days": SNAPSHOT_EVERY_DAYS,
            "horizon_days": HORIZON_DAYS,
            "label_min_units": LABEL_MIN_UNITS,
            "train_snapshots": ",".join(
                str(d) for d in sorted(train_rows["snapshot_date"].unique())
            ),
            "test_snapshots": ",".join(str(d) for d in sorted(test_rows["snapshot_date"].unique())),
            "top_k": TOP_K,
        }
    )
    mlflow.log_metrics(
        {
            "precision_at_top_k": result["precision_at_top_k"],
            "simple_rule_precision": result["simple_rule_precision"],
            "random_baseline": result["random_baseline"],
            "lift": result["lift"],
        }
    )

    example = test_rows[FEATURES].head(5)
    logged = mlflow.sklearn.log_model(
        model,
        artifact_path="model",
        signature=infer_signature(example, model.predict_proba(example)),
        input_example=example,
        pyfunc_predict_fn="predict_proba",  # loaded models return probabilities
        registered_model_name=MODEL_NAME,
    )

new_version = logged.registered_model_version
print(f"Run {run.info.run_id}: {result}")

# T36: does the model beat the obvious rule "what lost stock last month will lose again"?
# This is information, not a check: the Job does not fail if the model loses.
print(
    f"Top {TOP_K} precision: model {result['precision_at_top_k']:.0%}, "
    f"simple rule {result['simple_rule_precision']:.0%}, "
    f"random {result['random_baseline']:.1%} "
    f"(test snapshots: {test_rows['snapshot_date'].nunique()}, "
    f"real shrink cases: {result['test_positives']})"
)
print(f"Registered {MODEL_NAME} version {new_version}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Choose the champion
# MAGIC
# MAGIC The new version becomes the `champion` if there is no champion yet, if the champion
# MAGIC uses a different feature list (its score would not compare, and it could not score today's
# MAGIC rows), or if it scores at least as well as the current champion did.

# COMMAND ----------

client = MlflowClient()
try:
    current = client.get_model_version_by_alias(MODEL_NAME, "champion")
    current_run = client.get_run(current.run_id).data
    current_score = current_run.metrics["precision_at_top_k"]
    current_features = current_run.params.get("features")
except Exception:  # no champion yet
    current, current_score, current_features = None, None, None

replace, reason = replaces_champion(result["precision_at_top_k"], current_score, current_features)
if replace:
    client.set_registered_model_alias(MODEL_NAME, "champion", new_version)
    champion_version, champion_model = new_version, model
    print(f"Version {new_version} is now the champion: {reason}.")
else:
    champion_version = current.version
    champion_model = mlflow.sklearn.load_model(f"models:/{MODEL_NAME}@champion")
    print(f"Kept version {current.version} as champion: {reason}.")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Score every product with the champion

# COMMAND ----------

latest = features_at(position, position["date"].max())
scores = risk_scores(champion_model, latest)
scores["model_name"] = MODEL_NAME
scores["model_version"] = str(champion_version)
scores["scored_at"] = datetime.now(UTC).replace(tzinfo=None)

(
    spark.createDataFrame(scores)
    .write.mode("overwrite")
    .option("overwriteSchema", "true")
    .saveAsTable(table_name("gold", "risk_scores"))
)
display(spark.table(table_name("gold", "risk_scores")).orderBy("risk_rank").limit(TOP_K))

# COMMAND ----------

# MAGIC %md
# MAGIC ## Save the live scorer's starting snapshot
# MAGIC
# MAGIC The live consumer on the PC (T14) starts from each product's features and book stock as
# MAGIC of the last day, then updates them with every live event.

# COMMAND ----------

snapshot = serving_snapshot(position)
os.makedirs(os.path.dirname(SERVING_SNAPSHOT_PATH), exist_ok=True)
snapshot.to_parquet(SERVING_SNAPSHOT_PATH, index=False)
print(f"Saved {len(snapshot)} rows to {SERVING_SNAPSHOT_PATH}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## The site-level check: does area crime help forecast break-ins? (T65)
# MAGIC
# MAGIC A **simulated assumption**: the generator planted more break-ins where area crime is
# MAGIC higher. The break-ins are read from the security notes, as a business would read its
# MAGIC security log. Two forecasts, both learned from the earlier part of the history, are compared
# MAGIC with the break-ins in the last third: one gives every site the same share, the other scales
# MAGIC by area crime. This is information only: the Job never fails because of it.

# COMMAND ----------

import json
from datetime import timedelta

from pyspark.sql import functions as F

from shrink.pipeline.config import VOLUME_PATH
from shrink.pipeline.site_check import (
    break_ins_from_notes,
    crime_ratios,
    site_check,
    summary_lines,
)
from shrink.shared.area_crime import load_area_crime

notes_path = f"{VOLUME_PATH}/notes/notes.json"
if not os.path.exists(notes_path):
    print(f"Skipped: no notes at {notes_path}. Write and upload them first (T15).")
else:
    with open(notes_path, encoding="utf-8") as handle:
        notes = json.load(handle)
    # The newest upload of the warehouses table, for each warehouse's city.
    bronze_warehouses = spark.table(table_name("bronze", "warehouses"))
    newest = bronze_warehouses.agg(F.max("_source_modified_at")).first()[0]
    warehouses = (
        bronze_warehouses.where(F.col("_source_modified_at") == F.lit(newest))
        .select("warehouse_id", "city")
        .dropDuplicates(["warehouse_id"])
        .toPandas()
    )
    ratios = crime_ratios(warehouses, load_area_crime())
    # The history only: break-ins never fall in the live days, so counting those days would
    # bend both forecasts. Live rows come from Kafka; a business day ends at 05:00, so the last
    # history event (in the small hours) belongs to the day before.
    last_history_event = (
        spark.table(table_name("silver", "stock_events"))
        .where(~F.col("_source_file").startswith("kafka:"))
        .agg(F.max("event_time"))
        .first()[0]
    )
    history_end = (last_history_event - timedelta(hours=5)).date()
    site = site_check(break_ins_from_notes(notes), ratios, position["date"].min(), history_end)
    for line in summary_lines(site):
        print(line)
    display(spark.createDataFrame(site["sites"]))

    with mlflow.start_run(run_name="site_break_in_check"):
        mlflow.log_params(
            {
                "split_date": str(site["split_date"]),
                "train_days": site["train_days"],
                "test_days": site["test_days"],
                "sites": len(ratios),
                "assumption": site["assumption"][:500],
            }
        )
        mlflow.log_metrics(
            {
                "equal_error": site["equal_error"],
                "crime_error": site["crime_error"],
                "train_break_ins": site["train_break_ins"],
                "test_break_ins": site["test_break_ins"],
            }
        )
        mlflow.log_text("\n".join(summary_lines(site)), "site_check.txt")

# COMMAND ----------

checks = {
    f"top {TOP_K} precision {result['precision_at_top_k']:.0%} is at least 3x random "
    f"({result['random_baseline']:.1%})": result["precision_at_top_k"]
    >= 3 * result["random_baseline"],
    "the champion alias exists": client.get_model_version_by_alias(MODEL_NAME, "champion")
    is not None,
    f"every product is scored ({len(scores)} rows)": spark.table(table_name("gold", "risk_scores"))
    .select("warehouse_id", "product_id")
    .distinct()
    .count()
    == len(scores),
    "the live scorer's starting snapshot is saved": os.path.isfile(SERVING_SNAPSHOT_PATH),
}
for name, passed in checks.items():
    print(f"{'PASS' if passed else 'FAIL'}  {name}")
assert all(checks.values()), "The risk model does not meet SC-3; see FAIL lines above."
