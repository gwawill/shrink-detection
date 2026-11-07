"""Show what is in the Kafka topic, from the very first message, then stop.

    uv run python -m shrink.streaming.peek --max 10

It uses a brand-new consumer group each time, so it always starts from the beginning and never
disturbs the real consumers' place in the stream.
"""

import argparse
import time
import uuid

from confluent_kafka import Consumer, KafkaError

from shrink.streaming.messages import from_message
from shrink.streaming.settings import kafka_settings, topic


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Show messages in the Kafka topic.")
    parser.add_argument("--max", type=int, default=10, help="stop after this many messages")
    parser.add_argument("--timeout", type=float, default=20.0, help="seconds to wait in total")
    args = parser.parse_args(argv)

    consumer = Consumer(
        {
            **kafka_settings(),
            "group.id": f"shrink-peek-{uuid.uuid4().hex[:8]}",
            "auto.offset.reset": "earliest",  # a new group starts at the first message
            "enable.auto.commit": False,  # do not remember anything
        }
    )
    name = topic()
    consumer.subscribe([name])
    seen = 0
    deadline = time.monotonic() + args.timeout
    try:
        while seen < args.max and time.monotonic() < deadline:
            message = consumer.poll(1.0)
            if message is None:
                continue
            if message.error():
                if message.error().code() == KafkaError._PARTITION_EOF:
                    continue
                raise SystemExit(f"Kafka error: {message.error()}")
            event = from_message(message.value())
            seen += 1
            print(
                f"offset {message.offset():>5}  {event['event_id']}  {event['event_time']}  "
                f"{event['event_type']:<15} {event['warehouse_id']} {event['product_id']} "
                f"qty {event['quantity']}"
            )
    finally:
        consumer.close()
    print(f"Read {seen} message(s) from topic {name!r}.")


if __name__ == "__main__":
    main()
