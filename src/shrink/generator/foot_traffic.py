"""Fake weekly site activity at each warehouse (T56, revised in T58; specs/spec.md section 9).

Location-data companies estimate how many people visit a place from a sample of anonymous
phones, scaled up by machine learning. They never know who anyone is, report trends over weeks
and months, and show nothing for a place with fewer than 50 unique phones. This module makes
fake data of that kind: one row per warehouse per week with the estimated visits to the whole
site (NFR-20: nothing smaller than one warehouse-week, and every week far above 50 visits).

How a week's visits are made up:
- The workforce. A real distribution centre has hundreds of people on site each day, far more
  than the handful of employees the event generator names. Each warehouse gets its own steady
  daily headcount, and most of them come in each day.
- Drivers, for the stock that really moved: about one visit for every load of units received,
  shipped or transferred. "Really" matters. The books record what was written down; the trucks
  carry what physically moved. Two planted stories make those differ:
    - S4, bad receiving: the bad dock records more units than arrived, so fewer really came in.
    - S5, truck over-loading (if planted): trucks carry more than the shipments record.
  Visits follow the real movement, so comparing them with the books (T59) can show the gap.
- Estimation noise: each week's estimate is a few percent off either way.

It is built after the simulation from the finished events, with its own random numbers
(`default_rng([seed, 6])`), so nothing else changes when it is added (SC-26).

Before T58 this module also split visits into day, evening and night and planted a night-theft
trace. That was removed: a few thieves at night are far below the 50-phone rule, so real data
could never show them.
"""

from collections import Counter
from datetime import timedelta

import numpy as np
import pandas as pd

from shrink.generator.config import GeneratorConfig
from shrink.generator.world import World

SITE_HEADCOUNT = (300, 600)  # people on site per day at a large distribution centre
ATTENDANCE = (0.85, 0.95)  # share of them who come in on a given day
UNITS_PER_DRIVER_VISIT = 40  # roughly one truck visit for every 40 units that really move
MOVING_EVENT_TYPES = ("received", "shipped", "transferred_in", "transferred_out")
ESTIMATE_NOISE = 0.03  # each week's estimate is off by about 3% either way

FOOT_TRAFFIC_COLUMNS = ["warehouse_id", "week_start", "visits"]


def build_foot_traffic(
    cfg: GeneratorConfig,
    world: World,
    events: pd.DataFrame,
    answer_key: dict | None,
    hidden_key: dict | None = None,
) -> pd.DataFrame:
    """One row per warehouse per full week of history. `events` is the clean history."""
    rng = np.random.default_rng([cfg.seed, 6])  # separate from every other random choice
    n_weeks = cfg.days // 7
    start = pd.Timestamp(cfg.start_date)

    moving = events[events["event_type"].isin(MOVING_EVENT_TYPES)]
    week = ((moving["event_time"] - start) // pd.Timedelta(days=7)).astype(int)
    recorded = moving.assign(week=week, units=moving["quantity"].abs())
    real_units = Counter(
        {
            key: int(units)
            for key, units in recorded.groupby(["warehouse_id", "week"])["units"].sum().items()
        }
    )
    event_time = dict(zip(events["event_id"], events["event_time"], strict=True))
    for (warehouse_id, week_no), units in _unrecorded_movement(
        cfg, answer_key, hidden_key, event_time
    ):
        real_units[(warehouse_id, week_no)] += units

    rows = []
    for warehouse_id in world.warehouses["warehouse_id"]:
        headcount = rng.integers(*SITE_HEADCOUNT)  # this warehouse's usual daily headcount
        for week_no in range(n_weeks):
            workforce = headcount * 7 * rng.uniform(*ATTENDANCE)
            drivers = real_units[(warehouse_id, week_no)] / UNITS_PER_DRIVER_VISIT
            visits = (workforce + drivers) * rng.normal(1, ESTIMATE_NOISE)
            rows.append(
                {
                    "warehouse_id": warehouse_id,
                    "week_start": cfg.start_date + timedelta(days=7 * week_no),
                    "visits": int(round(visits)),
                }
            )
    return pd.DataFrame(rows, columns=FOOT_TRAFFIC_COLUMNS)


def _unrecorded_movement(
    cfg: GeneratorConfig, answer_key: dict | None, hidden_key: dict | None, event_time: dict
):
    """Units whose real movement differs from the books, as ((warehouse, week), units):
    negative for S4 (recorded as received but never arrived), positive for S5 (left on a truck
    without being recorded). S4 incidents name their receipt event, so its time comes from
    `event_time` (event id -> time)."""
    scenarios = [*(answer_key or {}).get("scenarios", []), *(hidden_key or {}).get("scenarios", [])]
    for scenario in scenarios:
        if scenario["scenario_id"] == "S4":
            for incident in scenario["incidents"]:
                missing = incident["units_recorded"] - incident["units_arrived"]
                when = event_time[incident["event_id"]]
                yield (scenario["warehouse_id"], _week(cfg, when)), -missing
        elif scenario["scenario_id"] == "S5":
            for incident in scenario["incidents"]:
                yield (scenario["warehouse_id"], _week(cfg, incident["time"])), incident["units"]


def _week(cfg: GeneratorConfig, when) -> int:
    return (pd.Timestamp(when) - pd.Timestamp(cfg.start_date)).days // 7
