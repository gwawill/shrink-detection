"""Weekly foot traffic in Silver, Gold and detection (T57, specs/spec.md section 9).

Plain pandas, so the Databricks notebooks and the tests share it:

- `clean_foot_traffic`: Silver's rules for the foot-traffic rows (right types, one row per
  warehouse-week, shares that add up).
- `weekly_view`: Gold's table: each warehouse-week's foot traffic next to the stock it lost
  that week.
- `add_foot_traffic_evidence`: detection adds one sentence to a night-theft finding when the
  foot traffic supports it: night visits made up more of all visits in the weeks of the losses
  than in other weeks.

A note on timing: a theft only shows up at the next count, which can be weeks later. So the
evidence compares the weeks inside a finding's loss period with the weeks outside it, never one
week's losses with that same week's visits.
"""

from datetime import timedelta

import pandas as pd

COLUMNS = ["warehouse_id", "week_start", "visits", "day_share", "evening_share", "night_share"]
SHARES = ["day_share", "evening_share", "night_share"]
SHARE_TOLERANCE = 0.01  # the three shares must add up to 1, give or take rounding
MIN_WEEKS = 3  # each side of a comparison needs at least this many weeks


def clean_foot_traffic(raw: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Silver's rules. Returns (clean rows, how many rows were dropped).

    A row is dropped if it has no warehouse or week, negative visits, a share outside 0 to 1,
    or shares that do not add up to 1. If a warehouse-week appears twice (a file uploaded
    again), the last row wins."""
    frame = raw.copy()
    frame["week_start"] = pd.to_datetime(frame["week_start"], errors="coerce").dt.date
    frame["visits"] = pd.to_numeric(frame["visits"], errors="coerce")
    for share in SHARES:
        frame[share] = pd.to_numeric(frame[share], errors="coerce")

    good = (
        frame["warehouse_id"].notna()
        & frame["week_start"].notna()
        & (frame["visits"] >= 0)
        & frame[SHARES].ge(0).all(axis=1)
        & frame[SHARES].le(1).all(axis=1)
        & ((frame[SHARES].sum(axis=1) - 1).abs() <= SHARE_TOLERANCE)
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
    """Gold's table: one row per warehouse-week of foot traffic, with the units and money that
    warehouse's counts found missing that week (gaps above zero; the Gold `daily_position`
    table records a gap on the day of a count)."""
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


def night_share_evidence(weekly: pd.DataFrame, warehouse_id: str, first_date, last_date):
    """One sentence, or None if the foot traffic does not support night theft here: the night
    share of visits in the weeks of the losses must be higher than in the other weeks."""
    rows = weekly[weekly["warehouse_id"] == warehouse_id]
    if rows.empty or first_date is None or last_date is None:
        return None
    week_end = rows["week_start"].map(lambda start: start + timedelta(days=6))
    during = (week_end >= first_date) & (rows["week_start"] <= last_date)
    inside, outside = rows.loc[during, "night_share"], rows.loc[~during, "night_share"]
    if len(inside) < MIN_WEEKS or len(outside) < MIN_WEEKS:
        return None
    if inside.mean() <= outside.mean():
        return None
    return (
        f"foot traffic: night visits were {inside.mean():.1%} of all visits in the weeks of "
        f"these losses, against {outside.mean():.1%} in other weeks"
    )


def add_foot_traffic_evidence(findings: pd.DataFrame, weekly: pd.DataFrame) -> pd.DataFrame:
    """Add the night-share sentence to each night-theft finding ("expensive products going
    missing", which happens on the night shift) that the foot traffic supports."""
    result = findings.copy()
    if weekly is None or weekly.empty:
        return result
    night_theft = (result["level"] == "warehouse") & (result["pattern"] == "expensive_products")
    for index in result.index[night_theft]:
        row = result.loc[index]
        sentence = night_share_evidence(
            weekly, row["warehouse_id"], row["first_date"], row["last_date"]
        )
        if sentence:
            result.at[index, "evidence"] = f"{row['evidence']}; {sentence}"
    return result
