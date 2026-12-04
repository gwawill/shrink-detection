"""Test-only helpers that build what the Databricks notebooks build, but in plain pandas."""

import pandas as pd

from shrink.shared.position import business_day, daily_position


def positions_for(dataset) -> pd.DataFrame:
    """The Gold daily-position table for a generated dataset (what 03_gold builds)."""
    events = dataset.events.merge(dataset.world.products[["product_id", "unit_price"]])
    through = business_day(events["event_time"].max())
    parts = [
        daily_position(group, through)
        for _, group in events.groupby(["warehouse_id", "product_id"])
    ]
    return pd.concat(parts, ignore_index=True)


def event_times(dataset) -> dict:
    """Event id -> event time, needed to place S4 incidents in time."""
    return dict(zip(dataset.events["event_id"], dataset.events["event_time"], strict=True))


def employees_with_workload(dataset) -> pd.DataFrame:
    """The employees table plus `events_handled`, what 04_detection adds (T68)."""
    handled = dataset.events.groupby("employee_id").size()
    employees = dataset.world.employees.copy()
    employees["events_handled"] = employees["employee_id"].map(handled).fillna(0).astype(int)
    return employees
