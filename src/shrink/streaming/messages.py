"""Turn a stock event into a Kafka message and back.

A Kafka message has a **key** and a **value**. The value is the event as JSON text. The key is
`warehouse_id|product_id`: Kafka keeps messages with the same key in order, so one product's
events at one warehouse always arrive in the order they happened.
"""

import json
import math
from datetime import datetime

import pandas as pd

MESSAGE_FIELDS = [
    "event_id",
    "event_time",
    "event_type",
    "warehouse_id",
    "product_id",
    "quantity",
    "employee_id",
    "shift",
    "dock_id",
    "transfer_id",
]


def _plain(value):
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, pd.Timestamp | datetime):
        return value.isoformat()
    if hasattr(value, "item"):  # numpy number -> Python number
        return value.item()
    return value


def to_message(event: dict) -> tuple[bytes, bytes]:
    """Return (key, value) bytes for one event."""
    body = {field: _plain(event.get(field)) for field in MESSAGE_FIELDS}
    key = f"{body['warehouse_id']}|{body['product_id']}"
    return key.encode("utf-8"), json.dumps(body).encode("utf-8")


def from_message(value: bytes) -> dict:
    """The event back from a message value, with `event_time` as a datetime again."""
    event = json.loads(value.decode("utf-8"))
    event["event_time"] = datetime.fromisoformat(event["event_time"])
    return event
