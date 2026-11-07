"""The expected-stock rule: turn one product's events at one warehouse into a daily position.

For each warehouse and product we keep a running "book" stock:

    book goes up with   received, transferred_in, returned
    book goes down with shipped, transferred_out, sold
    adjusted moves it either way (the quantity carries its own sign)

On a count, the gap is `book - counted` (positive means stock is missing), and then the book is
reset to the counted number, the way a real business corrects its books after a count.

This file is plain pandas, so it runs both in local tests and inside the Gold notebook on
Databricks (Spark hands each warehouse-and-product group to `daily_position`).
"""

from datetime import date, timedelta

import pandas as pd

from shrink.shared.events import STOCK_SIGN

# A warehouse's working day runs from 05:00 to 05:00, so a whole night shift (22:00 to 05:00)
# belongs to the day it started on, not to two calendar dates.
BUSINESS_DAY_STARTS_AT = timedelta(hours=5)


def business_day(when) -> date:
    return (when - BUSINESS_DAY_STARTS_AT).date()


MOVEMENT_COLUMNS = [
    "received",
    "shipped",
    "transferred_in",
    "transferred_out",
    "sold",
    "returned",
    "adjusted",
]

POSITION_COLUMNS = [
    "warehouse_id",
    "product_id",
    "date",
    *MOVEMENT_COLUMNS,
    "counts",
    "counted",
    "last_count_at",
    "expected_before_count",
    "gap_units",
    "gap_value",
    "expected_end_of_day",
    "unit_price",
]

# The same columns as a Spark schema, for `applyInPandas` in the Gold notebook.
POSITION_SCHEMA = (
    "warehouse_id string, product_id string, date date, "
    + ", ".join(f"{name} long" for name in MOVEMENT_COLUMNS)
    + ", counts int, counted long, last_count_at timestamp, expected_before_count long, "
    "gap_units long, gap_value double, expected_end_of_day long, unit_price double"
)

_NULLABLE_INTS = ["counted", "expected_before_count", "gap_units", "expected_end_of_day"]


def daily_position(events: pd.DataFrame, through: date | None = None) -> pd.DataFrame:
    """Return one row per business day for ONE warehouse and product.

    `events` needs: event_id, event_time, event_type, warehouse_id, product_id, quantity,
    unit_price. Days with no events are filled in, so every day from the first event to
    `through` (or to the last event, if not given) has a row.

    Columns of the result:
    - one column per movement type: total units moved that day
    - counts: how many counts happened that day
    - counted: the last counted number that day (empty if no count)
    - last_count_at: when that count happened
    - expected_before_count: what the books said just before the first count that day
    - gap_units: expected minus counted, summed over the day's counts (empty if no real count;
      the very first count is the opening balance, not a gap)
    - gap_value: gap_units times the unit price
    - expected_end_of_day: the book stock when the day ends
    """
    if events.empty:
        return pd.DataFrame(columns=POSITION_COLUMNS)

    events = events.sort_values(["event_time", "event_id"], kind="stable")
    warehouse_id = events["warehouse_id"].iloc[0]
    product_id = events["product_id"].iloc[0]
    unit_price = float(events["unit_price"].iloc[0])

    days: dict = {}
    book = None  # unknown until the first count
    for event in events.itertuples(index=False):
        day = business_day(event.event_time)
        row = days.setdefault(day, _empty_day())
        quantity = int(event.quantity)

        if event.event_type == "counted":
            if book is not None:  # the first count ever is the opening balance, not a gap
                if row["expected_before_count"] is None:
                    row["expected_before_count"] = book
                row["gap_units"] = (row["gap_units"] or 0) + (book - quantity)
            row["counts"] += 1
            row["counted"] = quantity
            row["last_count_at"] = event.event_time
            book = quantity
        else:
            row[event.event_type] += quantity
            book = (book or 0) + STOCK_SIGN[event.event_type] * quantity
        row["expected_end_of_day"] = book

    # One row for every day from the first to the last, carrying the book stock through
    # days with no events.
    rows = []
    book = None
    last_day = max(max(days), through) if through else max(days)
    for day in pd.date_range(min(days), last_day, freq="D").date:
        row = days.get(day, _empty_day())
        if row["expected_end_of_day"] is None:
            row["expected_end_of_day"] = book
        book = row["expected_end_of_day"]
        rows.append({"date": day, **row})

    result = pd.DataFrame(rows)
    result.insert(0, "product_id", product_id)
    result.insert(0, "warehouse_id", warehouse_id)
    result["unit_price"] = unit_price
    for column in _NULLABLE_INTS:
        result[column] = result[column].astype("Int64")  # whole numbers that can be empty
    result["gap_value"] = (result["gap_units"].astype("Float64") * unit_price).round(2)
    return result[POSITION_COLUMNS]


def _empty_day() -> dict:
    return {
        **{name: 0 for name in MOVEMENT_COLUMNS},
        "counts": 0,
        "counted": None,
        "last_count_at": pd.NaT,
        "expected_before_count": None,
        "gap_units": None,
        "expected_end_of_day": None,
    }
