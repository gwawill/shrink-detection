"""Weekly site activity in Silver and Gold (T57, revised in T58; specs/spec.md section 9).

Plain pandas, so the Databricks notebooks and the tests share it:

- `clean_foot_traffic`: Silver's rules for the rows (right types, one row per warehouse-week,
  and at least 50 visits, the privacy threshold below which real location data shows nothing).
- `weekly_view`: Gold's table: each warehouse-week's visits next to the stock its counts found
  missing that week.

Before T58 this module also handled day/evening/night shares and a night-theft evidence
sentence. Those were removed: real location data hides places with fewer than 50 phones, so a
few night thieves could never show.
"""

from datetime import timedelta

import pandas as pd

COLUMNS = ["warehouse_id", "week_start", "visits"]
MIN_VISITS = 50  # below this, real location data shows nothing (privacy threshold)


def clean_foot_traffic(raw: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Silver's rules. Returns (clean rows, how many rows were dropped).

    A row is dropped if it has no warehouse or week, or fewer than 50 visits (which real data
    would never show). Columns from older versions (such as night shares) are ignored. If a
    warehouse-week appears twice (a file uploaded again), the last row wins."""
    frame = raw.copy()
    frame["week_start"] = pd.to_datetime(frame["week_start"], errors="coerce").dt.date
    frame["visits"] = pd.to_numeric(frame["visits"], errors="coerce")
    good = (
        frame["warehouse_id"].notna()
        & frame["week_start"].notna()
        & (frame["visits"] >= MIN_VISITS)
    )
    clean = (
        frame[good]
        .drop_duplicates(["warehouse_id", "week_start"], keep="last")
        .astype({"visits": int})
        .sort_values(["warehouse_id", "week_start"])
        .reset_index(drop=True)
    )
    return clean[COLUMNS], int((~good).sum())


def weekly_view(foot_traffic: pd.DataFrame, position: pd.DataFrame) -> pd.DataFrame:
    """Gold's table: one row per warehouse-week, with the units and money that warehouse's
    counts found missing that week (gaps above zero; the Gold `daily_position` table records a
    gap on the day of a count)."""
    if foot_traffic.empty:
        return foot_traffic.assign(loss_units=[], loss_value=[])
    first = min(foot_traffic["week_start"])
    gaps = position.loc[position["gap_units"].fillna(0) > 0, ["warehouse_id", "date"]].copy()
    gaps["loss_units"] = position.loc[gaps.index, "gap_units"].astype(int)
    gaps["loss_value"] = position.loc[gaps.index, "gap_value"].fillna(0.0)
    days = (pd.to_datetime(gaps["date"]) - pd.Timestamp(first)).dt.days
    gaps["week_start"] = [first + timedelta(days=7 * (d // 7)) for d in days]
    losses = gaps.groupby(["warehouse_id", "week_start"], as_index=False)[
        ["loss_units", "loss_value"]
    ].sum()
    view = foot_traffic.merge(losses, on=["warehouse_id", "week_start"], how="left")
    view["loss_units"] = view["loss_units"].fillna(0).astype(int)
    view["loss_value"] = view["loss_value"].fillna(0.0).round(2)
    return view
