"""Score each live event as it arrives, and decide whether it deserves an alert (FR-10).

At start-up the scorer gets a **starting snapshot** from Databricks: for every warehouse and
product, the risk model's features and the book stock as of the last history day. Each live
event then updates that product's numbers, the same way Gold would:

- a count compares the book with the shelf; a shortfall adds to the "units missing" features
- a write-off adds to `writeoff_units_30d`; deliveries and sales add to their own features
- every movement updates the book stock

and the champion model re-scores the product. An event raises an **alert** when it is risky in
itself (a count that came up short, or a write-off) AND the product's risk score is at least
ALERT_THRESHOLD.

Simplification for the PoC: the "last 30/90 days" features only grow during the live run; old
days do not drop out of the window. Over a few live days that hardly matters.
"""

from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from shrink.pipeline.features import FEATURES
from shrink.shared.events import STOCK_SIGN

ALERT_THRESHOLD = 0.8


@dataclass
class ScoredEvent:
    event: dict
    risk_score: float
    gap: int | None  # units missing at this count (None if not a count, or no book to compare)
    alert: bool
    latency_seconds: float | None  # from Kafka receiving the message to the score being ready


def alert_row(result: ScoredEvent, model_version: str) -> dict:
    """The `alerts` row for a scored event. Employee, shift and dock are kept (since T26), so
    the investigator can follow those threads from a live alert."""
    event = result.event
    return {
        "event_id": event["event_id"],
        "event_time": event["event_time"],
        "event_type": event["event_type"],
        "warehouse_id": event["warehouse_id"],
        "product_id": event["product_id"],
        "quantity": int(event["quantity"]),
        "risk_score": result.risk_score,
        "model_version": model_version,
        "employee_id": event.get("employee_id"),
        "shift": event.get("shift"),
        "dock_id": event.get("dock_id"),
    }


class LiveScorer:
    def __init__(self, model, snapshot: pd.DataFrame, model_version: str):
        """`snapshot` has warehouse_id, product_id, the FEATURES and `book_stock`."""
        self.model = model
        self.model_version = model_version
        self.features = {
            (row["warehouse_id"], row["product_id"]): {name: float(row[name]) for name in FEATURES}
            for row in snapshot.to_dict("records")
        }
        self.book = {
            (row["warehouse_id"], row["product_id"]): (
                None if pd.isna(row["book_stock"]) else int(row["book_stock"])
            )
            for row in snapshot.to_dict("records")
        }
        # The warehouse feature is "missing units per product"; keep each warehouse's product
        # count so a shortfall can be spread over it.
        self.products_per_warehouse = snapshot.groupby("warehouse_id")["product_id"].nunique()

    def update(self, event: dict) -> int | None:
        """Apply one event to the product's numbers. Returns the gap if it was a count."""
        pair = (event["warehouse_id"], event["product_id"])
        features = self.features.get(pair)
        if features is None:  # a product the model has never seen: nothing to update
            return None
        kind, quantity = event["event_type"], int(event["quantity"])
        gap = None

        if kind == "counted":
            book = self.book.get(pair)
            if book is not None:
                gap = book - quantity
                features["counts_90d"] += 1
                if gap > 0:
                    features["short_units_30d"] += gap
                    features["short_units_90d"] += gap
                    features["short_counts_90d"] += 1
                    share = gap / self.products_per_warehouse[event["warehouse_id"]]
                    for (warehouse, _), other in self.features.items():
                        if warehouse == event["warehouse_id"]:
                            other["warehouse_short_per_product_90d"] += share
            self.book[pair] = quantity
            return gap

        if kind == "adjusted" and quantity < 0:
            features["writeoff_units_30d"] += -quantity
        elif kind == "received":
            features["received_units_30d"] += quantity
        elif kind == "sold":
            features["sold_units_30d"] += quantity
        if self.book.get(pair) is not None and kind in STOCK_SIGN:
            self.book[pair] += STOCK_SIGN[kind] * quantity
        return gap

    def score(self, pair: tuple[str, str]) -> float:
        row = pd.DataFrame([self.features[pair]], columns=FEATURES)
        return float(self.model.predict_proba(row)[0, 1])

    def process(self, event: dict, kafka_timestamp: datetime | None = None) -> ScoredEvent:
        """Update and score one event. `kafka_timestamp` is when Kafka received the message."""
        pair = (event["warehouse_id"], event["product_id"])
        gap = self.update(event)
        risk = self.score(pair) if pair in self.features else 0.0
        risky = (event["event_type"] == "counted" and gap is not None and gap > 0) or (
            event["event_type"] == "adjusted" and int(event["quantity"]) < 0
        )
        latency = None
        if kafka_timestamp is not None:
            latency = (datetime.now(kafka_timestamp.tzinfo) - kafka_timestamp).total_seconds()
        return ScoredEvent(
            event=event,
            risk_score=round(risk, 4),
            gap=gap,
            alert=risky and risk >= ALERT_THRESHOLD,
            latency_seconds=latency,
        )
