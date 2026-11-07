"""Send live stock events to the Kafka topic, a few per second, like a real system would.

    uv run python -m shrink.streaming.produce --limit 50 --rate 5

The live events come from the generator (`data/generated/live/live_events.parquet`) in time
order. A small state file remembers how far it got, so the next run carries on from there
instead of sending the same events again. `--from-start` forgets that and starts over.
"""

import argparse
import json
import time
from pathlib import Path

import pandas as pd
from confluent_kafka import Producer

from shrink.streaming.messages import to_message
from shrink.streaming.settings import kafka_settings, topic

DEFAULT_SOURCE = Path("data/generated/live/live_events.parquet")


def state_file_for(source: Path) -> Path:
    return source.with_name("producer_state.json")


def read_position(state_file: Path) -> int:
    if not state_file.is_file():
        return 0
    return int(json.loads(state_file.read_text(encoding="utf-8"))["next_index"])


def write_position(state_file: Path, next_index: int) -> None:
    state_file.write_text(json.dumps({"next_index": next_index}) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Send live stock events to Kafka.")
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--limit", type=int, default=50, help="how many events to send")
    parser.add_argument("--rate", type=float, default=5.0, help="events per second")
    parser.add_argument("--from-start", action="store_true", help="start from the first event")
    args = parser.parse_args(argv)

    if not args.source.is_file():
        raise SystemExit(f"No live events at {args.source}. Run the generator first.")
    events = pd.read_parquet(args.source).sort_values(["event_time", "event_id"], kind="stable")
    state_file = state_file_for(args.source)
    start = 0 if args.from_start else read_position(state_file)
    batch = events.iloc[start : start + args.limit]
    if batch.empty:
        print(f"All {len(events):,} live events have been sent. Use --from-start to send again.")
        return

    producer = Producer(kafka_settings())
    name = topic()
    delivered, failed = [], []

    def on_delivery(error, message):
        (failed if error else delivered).append(error or message.offset())

    for event in batch.to_dict("records"):
        key, value = to_message(event)
        producer.produce(name, key=key, value=value, on_delivery=on_delivery)
        producer.poll(0)  # let confluent-kafka run delivery callbacks
        time.sleep(1 / args.rate)
    producer.flush(30)  # wait until every message is confirmed (or 30 seconds pass)

    write_position(state_file, start + len(delivered))
    first, last = batch.iloc[0], batch.iloc[-1]
    print(f"Sent {len(delivered)} events to topic {name!r} ({len(failed)} failed).")
    print(f"From {first['event_id']} ({first['event_time']})")
    print(f"  to {last['event_id']} ({last['event_time']}).")
    print(f"{len(events) - start - len(delivered):,} live events left to send.")
    if failed:
        raise SystemExit(f"First failure: {failed[0]}")


if __name__ == "__main__":
    main()
