# Databricks notebook source
# MAGIC %md
# MAGIC # 06 Publish: copy the finished results to Supabase
# MAGIC
# MAGIC The API and dashboard read from Supabase (an always-on Postgres database), not from
# MAGIC Databricks. This notebook copies the two small finished tables across:
# MAGIC
# MAGIC | Databricks table | Supabase table |
# MAGIC |---|---|
# MAGIC | `gold_shrink_findings` | `findings` |
# MAGIC | `gold_risk_scores` | `risk_scores` |
# MAGIC
# MAGIC Each run replaces both Supabase tables in one transaction, so readers never see a half-done
# MAGIC mix. The Supabase address and password come from the Databricks secret scope `shrink-poc`,
# MAGIC so they never appear in code or git.
# MAGIC
# MAGIC **How to run:** run `04_detection` and `05_risk_model` first, then attach **Serverless**
# MAGIC compute and **Run all**.

# COMMAND ----------

# MAGIC %pip install sqlalchemy==2.1.8 "psycopg[binary]==3.2.13" pgvector==0.5.1 --quiet

# COMMAND ----------

# Installing libraries restarts Python, so the setup comes after the install.
import os
import sys

repo_src = os.path.abspath(os.path.join(os.getcwd(), "..", "src"))
if repo_src not in sys.path:
    sys.path.insert(0, repo_src)

from sqlalchemy import text

from shrink.db.connection import make_engine
from shrink.db.publish import FINDING_FIELDS, RISK_FIELDS, publish
from shrink.pipeline.config import table_name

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

counts = publish(engine, findings, risk_scores)

checks = {
    f"findings: {counts['findings']} in Supabase, {len(findings)} in Databricks": counts["findings"]
    == len(findings),
    f"risk_scores: {counts['risk_scores']} in Supabase, {len(risk_scores)} in Databricks": counts[
        "risk_scores"
    ]
    == len(risk_scores),
}
for name, passed in checks.items():
    print(f"{'PASS' if passed else 'FAIL'}  {name}")
assert all(checks.values()), "Supabase does not match Databricks; see FAIL lines above."
