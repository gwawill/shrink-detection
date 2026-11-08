"""The live consumer: read events from Kafka, score each one, and write alerts to Supabase.

    uv run python -m shrink.streaming.consume --idle-timeout 30

At start-up it downloads two things from Databricks, once:
- the champion risk model (from MLflow in Unity Catalog), and
- the starting snapshot that 05_risk_model saved in the Volume.

Then it scores every event locally, so there is no call to Databricks per event (SC-4). It stops
after `--idle-timeout` seconds without new messages, or after `--max-events`.

It uses the consumer group `shrink-live-scorer`, so Kafka remembers how far it has read: the next
run carries on with new events instead of scoring old ones again.
"""

import argparse
import io
import os
import statistics
import time
from datetime import UTC, datetime

# MLflow reads these when it is imported, so they must be set first: no progress bars, and no
# advertising hint in the output.
os.environ.setdefault("MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR", "false")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

import mlflow  # noqa: E402
import pandas as pd
from confluent_kafka import Consumer, KafkaError
from databricks.sdk import WorkspaceClient
from dotenv import load_dotenv
from mlflow.tracking import MlflowClient
from sqlalchemy import insert

from shrink.db.connection import make_engine
from shrink.db.models import Alert
from shrink.pipeline.config import MODEL_NAME, SERVING_SNAPSHOT_PATH
from shrink.streaming.live_scoring import ALERT_THRESHOLD, LiveScorer
from shrink.streaming.messages import from_message
from shrink.streaming.settings import kafka_settings, topic

CONSUMER_GROUP = "shrink-live-scorer"


def load_champion():
    """Return (model, version) for the model with the `champion` alias."""
    mlflow.set_tracking_uri("databricks")  # uses DATABRICKS_HOST and DATABRICKS_TOKEN
    mlflow.set_registry_uri("databricks-uc")
    version = MlflowClient().get_model_version_by_alias(MODEL_NAME, "champion").version
    model = mlflow.sklearn.load_model(f"models:/{MODEL_NAME}@champion")
    return model, str(version)


def load_snapshot() -> pd.DataFrame:
    download = WorkspaceClient().files.download(SERVING_SNAPSHOT_PATH)
    return pd.read_parquet(io.BytesIO(download.contents.read()))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Score live events and write alerts.")
    parser.add_argument("--idle-timeout", type=float, default=30.0, help="seconds without news")
    parser.add_argument("--max-events", type=int, default=None, help="stop after this many")
    args = parser.parse_args(argv)

    load_dotenv()
    started = time.monotonic()
    model, version = load_champion()
    scorer = LiveScorer(model, load_snapshot(), version)
    engine = make_engine()
    print(
        f"Ready in {time.monotonic() - started:.0f}s: {MODEL_NAME} version {version}, "
        f"{len(scorer.features)} products. Alerts at risk >= {ALERT_THRESHOLD}."
    )

    consumer = Consumer(
        {
            **kafka_settings(),
            "group.id": CONSUMER_GROUP,
            "auto.offset.reset": "earliest",  # first run: start at the first message
            "enable.auto.commit": True,  # remember how far we got
        }
    )
    # Joining the consumer group can take a while (Kafka may first wait for an earlier run's
    # session to expire). So the "quiet for N seconds" timer only starts once Kafka has actually
    # given us the topic's partitions.
    joined_at: list[float] = []

    def on_assign(consumer, partitions):
        joined_at.append(time.monotonic())
        print(f"Joined the stream after {joined_at[0] - joined_from:.0f}s; waiting for events.")

    joined_from = time.monotonic()
    consumer.subscribe([topic()], on_assign=on_assign)
    scored, alerts, latencies = 0, 0, []
    last_message = None
    try:
        while True:
            quiet_since = last_message or (joined_at[0] if joined_at else None)
            if quiet_since is not None and time.monotonic() - quiet_since >= args.idle_timeout:
                break
            if args.max_events is not None and scored >= args.max_events:
                break
            message = consumer.poll(1.0)
            if message is None:
                continue
            if message.error():
                if message.error().code() == KafkaError._PARTITION_EOF:
                    continue
                raise SystemExit(f"Kafka error: {message.error()}")
            last_message = time.monotonic()

            _, timestamp_ms = message.timestamp()
            received = datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC)
            result = scorer.process(from_message(message.value()), received)
            scored += 1
            if result.latency_seconds is not None:
                latencies.append(result.latency_seconds)
            if result.alert:
                alerts += 1
                event = result.event
                with engine.begin() as connection:
                    connection.execute(
                        insert(Alert),
                        {
                            "event_id": event["event_id"],
                            "event_time": event["event_time"],
                            "event_type": event["event_type"],
                            "warehouse_id": event["warehouse_id"],
                            "product_id": event["product_id"],
                            "quantity": int(event["quantity"]),
                            "risk_score": result.risk_score,
                            "model_version": version,
                        },
                    )
                detail = (
                    f"gap {result.gap}" if result.gap is not None else f"qty {event['quantity']}"
                )
                print(
                    f"ALERT  {event['event_id']}  {event['event_type']:<9} "
                    f"{event['warehouse_id']} {event['product_id']}  {detail}  "
                    f"risk {result.risk_score:.3f}"
                )
    finally:
        consumer.close()

    print(f"Scored {scored} events, raised {alerts} alerts.")
    if latencies:
        print(
            f"Seconds from Kafka to score: median {statistics.median(latencies):.2f}, "
            f"max {max(latencies):.2f}"
        )


if __name__ == "__main__":
    main()
