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
    SNAPSHOT_EVERY_DAYS,
    features_at,
    serving_snapshot,
    training_table,
)
from shrink.pipeline.model import MODEL_PARAMS, TOP_K, evaluate, risk_scores, time_split, train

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
# MAGIC The new version becomes the `champion` if there is no champion yet, or if it scores at
# MAGIC least as well as the current champion did.

# COMMAND ----------

client = MlflowClient()
try:
    current = client.get_model_version_by_alias(MODEL_NAME, "champion")
    current_score = client.get_run(current.run_id).data.metrics["precision_at_top_k"]
except Exception:  # no champion yet
    current, current_score = None, None

if current is None or result["precision_at_top_k"] >= current_score:
    client.set_registered_model_alias(MODEL_NAME, "champion", new_version)
    champion_version, champion_model = new_version, model
    print(f"Version {new_version} is now the champion ({result['precision_at_top_k']:.2f}).")
else:
    champion_version = current.version
    champion_model = mlflow.sklearn.load_model(f"models:/{MODEL_NAME}@champion")
    print(f"Kept version {current.version} as champion ({current_score:.2f} beats this run).")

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
