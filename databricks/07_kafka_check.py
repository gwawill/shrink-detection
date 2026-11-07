# Databricks notebook source
# MAGIC %md
# MAGIC # 07 Kafka check: can Databricks read the live topic on Aiven?
# MAGIC
# MAGIC A small test before T14 builds on it. It reads whatever is in the `stock-events` topic
# MAGIC (from the first message to the last) and shows a few events.
# MAGIC
# MAGIC The connection details come from the Databricks secret scope `shrink-poc`:
# MAGIC `kafka-bootstrap`, `kafka-username`, `kafka-password` and `kafka-ca` (Aiven's CA
# MAGIC certificate, used to check the encrypted connection).
# MAGIC
# MAGIC **How to run:** send some events from the PC first
# MAGIC (`uv run python -m shrink.streaming.produce`), then attach **Serverless** compute and
# MAGIC **Run all**.

# COMMAND ----------

from pyspark.sql import functions as F

SCOPE = "shrink-poc"
username = dbutils.secrets.get(SCOPE, "kafka-username")
password = dbutils.secrets.get(SCOPE, "kafka-password")

# Databricks ships its own copy of the Kafka library under the name "kafkashaded", so the login
# module's name starts with that.
login = (
    "kafkashaded.org.apache.kafka.common.security.scram.ScramLoginModule required "
    f'username="{username}" password="{password}";'
)
kafka_options = {
    "kafka.bootstrap.servers": dbutils.secrets.get(SCOPE, "kafka-bootstrap"),
    "kafka.security.protocol": "SASL_SSL",
    "kafka.sasl.mechanism": "SCRAM-SHA-256",
    "kafka.sasl.jaas.config": login,
    # Check Aiven's certificate against its CA, given as PEM text (no files needed).
    "kafka.ssl.truststore.type": "PEM",
    "kafka.ssl.truststore.certificates": dbutils.secrets.get(SCOPE, "kafka-ca"),
    "subscribe": "stock-events",
}

# COMMAND ----------

# A one-off (batch) read of everything currently in the topic.
raw = (
    spark.read.format("kafka")
    .options(**kafka_options)
    .option("startingOffsets", "earliest")
    .option("endingOffsets", "latest")
    .load()
)
messages = raw.select(
    F.col("partition"),
    F.col("offset"),
    F.col("key").cast("string").alias("key"),
    F.col("value").cast("string").alias("value"),
    F.col("timestamp").alias("kafka_timestamp"),
)
count = messages.count()
print(f"{'PASS' if count > 0 else 'FAIL'}  Databricks read {count} message(s) from Aiven")
display(messages.orderBy("partition", "offset").limit(10))
