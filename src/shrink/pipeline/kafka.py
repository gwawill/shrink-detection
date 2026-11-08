"""Reading the Aiven Kafka topic from Databricks (Spark). Used by 01_bronze and 07_kafka_check.

The connection details come from the Databricks secret scope; this module only knows the names
and how to put them together, so it can be tested on the PC with a fake secret reader.
"""

from collections.abc import Callable

from shrink.pipeline.config import KAFKA_TOPIC

SECRET_SCOPE = "shrink-poc"

# The JSON in each message's value (see shrink.streaming.messages), as a Spark schema.
LIVE_EVENT_SCHEMA = (
    "event_id string, event_time timestamp, event_type string, warehouse_id string, "
    "product_id string, quantity long, employee_id string, shift string, dock_id string, "
    "transfer_id string"
)


def kafka_options(secret: Callable[[str], str]) -> dict[str, str]:
    """Spark Kafka options. `secret(key)` returns a value from the `shrink-poc` secret scope,
    e.g. `lambda key: dbutils.secrets.get("shrink-poc", key)`."""
    # Databricks ships its own copy of the Kafka library under the name "kafkashaded".
    login = (
        "kafkashaded.org.apache.kafka.common.security.scram.ScramLoginModule required "
        f'username="{secret("kafka-username")}" password="{secret("kafka-password")}";'
    )
    return {
        "kafka.bootstrap.servers": secret("kafka-bootstrap"),
        "kafka.security.protocol": "SASL_SSL",
        "kafka.sasl.mechanism": "SCRAM-SHA-256",
        "kafka.sasl.jaas.config": login,
        "kafka.ssl.truststore.type": "PEM",
        "kafka.ssl.truststore.certificates": secret("kafka-ca"),
        "subscribe": KAFKA_TOPIC,
    }
