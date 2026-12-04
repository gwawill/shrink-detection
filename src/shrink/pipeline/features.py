"""Training rows for the risk model (FR-9), built only from the Gold daily-position table.

Every SNAPSHOT_EVERY_DAYS days we take a snapshot. For each warehouse and product, a snapshot row
has:

- features: what we knew on that day, using only days up to and including the snapshot;
- label: did the product come up short by LABEL_MIN_UNITS or more in the next HORIZON_DAYS?

Using only the past for features, and only the future for the label, is what stops the model
from "seeing the future" and looking better than it is.
"""

from datetime import date, timedelta

import pandas as pd

SNAPSHOT_EVERY_DAYS = 30
HORIZON_DAYS = 30
LABEL_MIN_UNITS = 3  # counting noise never adds up to 3 units for one product

# `unit_price` is still in every row, but not a feature (T71): with only a few snapshots to learn
# from, the model used price to tell products apart instead of their own recent losses.
FEATURES = [
    "short_units_30d",  # units missing at counts in the last 30 days
    "short_units_90d",
    "short_counts_90d",  # how many counts came up short in the last 90 days
    "counts_90d",  # how many counts happened in the last 90 days
    "warehouse_short_per_product_90d",  # how the whole warehouse has been doing
    "writeoff_units_30d",  # units written off as damaged in the last 30 days
    "received_units_30d",
    "sold_units_30d",
]
# Features that can only raise the risk, never lower it (see MONOTONE in model.py).
RISING = [
    "short_units_30d",
    "short_units_90d",
    "short_counts_90d",
    "warehouse_short_per_product_90d",
]


def snapshot_dates(position: pd.DataFrame) -> list[date]:
    """Snapshot days whose full label window still fits inside the data."""
    first, last = position["date"].min(), position["date"].max()
    days = []
    day = first + timedelta(days=SNAPSHOT_EVERY_DAYS)
    while day + timedelta(days=HORIZON_DAYS) <= last:
        days.append(day)
        day += timedelta(days=SNAPSHOT_EVERY_DAYS)
    return days


def features_at(position: pd.DataFrame, snapshot: date) -> pd.DataFrame:
    """One row per warehouse and product, describing what was known on `snapshot`."""
    pair = ["warehouse_id", "product_id"]
    short = position["gap_units"].fillna(0).clip(lower=0).astype(int)
    frame = position.assign(short=short, short_count=(short > 0).astype(int))

    def window(days: int) -> pd.DataFrame:
        start = snapshot - timedelta(days=days - 1)
        return frame[(frame["date"] >= start) & (frame["date"] <= snapshot)]

    last_30, last_90 = window(30), window(90)
    rows = frame[frame["date"] <= snapshot].groupby(pair)["unit_price"].first().to_frame()
    rows["short_units_30d"] = last_30.groupby(pair)["short"].sum()
    rows["short_units_90d"] = last_90.groupby(pair)["short"].sum()
    rows["short_counts_90d"] = last_90.groupby(pair)["short_count"].sum()
    rows["counts_90d"] = last_90.groupby(pair)["counts"].sum()
    rows["writeoff_units_30d"] = (
        (-last_30["adjusted"])
        .clip(lower=0)
        .groupby([last_30["warehouse_id"], last_30["product_id"]])
        .sum()
    )
    rows["received_units_30d"] = last_30.groupby(pair)["received"].sum()
    rows["sold_units_30d"] = last_30.groupby(pair)["sold"].sum()

    per_warehouse = (
        last_90.groupby("warehouse_id")["short"].sum()
        / last_90.groupby("warehouse_id")["product_id"].nunique()
    )
    rows = rows.reset_index()
    rows["warehouse_short_per_product_90d"] = rows["warehouse_id"].map(per_warehouse)
    rows[FEATURES] = rows[FEATURES].fillna(0).astype(float)
    rows.insert(2, "snapshot_date", snapshot)
    return rows


def labels_after(position: pd.DataFrame, snapshot: date) -> pd.Series:
    """1 if the product came up short by LABEL_MIN_UNITS or more in the next HORIZON_DAYS."""
    end = snapshot + timedelta(days=HORIZON_DAYS)
    future = position[(position["date"] > snapshot) & (position["date"] <= end)]
    short = future["gap_units"].fillna(0).clip(lower=0)
    total = short.groupby([future["warehouse_id"], future["product_id"]]).sum()
    return (total >= LABEL_MIN_UNITS).astype(int).rename("label")


def training_table(position: pd.DataFrame) -> pd.DataFrame:
    """Features and labels for every snapshot that has a complete label window."""
    parts = []
    for snapshot in snapshot_dates(position):
        rows = features_at(position, snapshot)
        labels = labels_after(position, snapshot)
        rows = rows.join(labels, on=["warehouse_id", "product_id"])
        rows["label"] = rows["label"].fillna(0).astype(int)
        parts.append(rows)
    return pd.concat(parts, ignore_index=True)


def serving_snapshot(position: pd.DataFrame) -> pd.DataFrame:
    """The live scorer's starting point: features as of the last day, plus each product's book
    stock at the end of that day. `position` needs the `expected_end_of_day` column too."""
    last = position["date"].max()
    snapshot = features_at(position, last)
    book = position[position["date"] == last].set_index(["warehouse_id", "product_id"])[
        "expected_end_of_day"
    ]
    snapshot["book_stock"] = (
        snapshot.set_index(["warehouse_id", "product_id"]).index.map(book).astype("Int64")
    )
    return snapshot
