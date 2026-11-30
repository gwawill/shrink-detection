"""Fake weekly foot traffic around each warehouse (T56, specs/spec.md section 9).

Location-data companies estimate how many people visit a place, and when, from anonymous phone
data. They never know who anyone is, and only report figures for groups big enough to protect
privacy. This module makes fake data of that kind: one row per warehouse per week, with the
estimated visits and the share of them in the day, evening and night (NFR-20: nothing smaller
than one warehouse-week, nothing about a person).

How a week's visits are made up:
- Staff: each shift's employees come in on most days (about 90% attendance).
- Outside visitors: drivers and suppliers, roughly one for every few deliveries, shipments and
  transfers recorded on that shift that week.
- Estimation noise: real figures are estimates from a sample of phones, so each shift's count is
  off by a few percent either way, and the small night counts by more.

The one planted trace (FR-40): on nights with a theft at the night-theft warehouse (S1), now and
then an extra night visit. Over the theft weeks that warehouse's night share rises a
little; in any single week it is easily lost in the noise (SC-27). People data cannot show the
other stories, so they leave no trace here.

It is built after the simulation from the finished events, with its own random numbers
(`default_rng([seed, 6])`), so nothing else changes when it is added (SC-26).
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd

from shrink.generator.config import GeneratorConfig
from shrink.generator.world import World

SHIFTS = ("day", "evening", "night")
ATTENDANCE = (0.85, 0.95)  # share of a shift's staff who come in on a given day
VISITORS_PER_DOCK_EVENT = 0.3  # trucks often carry several deliveries or shipments
DOCK_EVENT_TYPES = ("received", "shipped", "transferred_in", "transferred_out")
# Each shift's estimate is off by about this much either way. Estimates are roughest where few
# people are counted (a sample of phones tells little about a dozen people), so nights, with
# only a skeleton crew, are much noisier than days.
ESTIMATE_NOISE = {"day": 0.06, "evening": 0.06, "night": 0.15}
# Extra night visits per theft night, on average. Well under one: not every thief carries a
# phone in the data's sample, so most theft nights add nothing that can be counted.
THEFT_NIGHT_VISITS = 0.3

FOOT_TRAFFIC_COLUMNS = [
    "warehouse_id",
    "week_start",
    "visits",
    "day_share",
    "evening_share",
    "night_share",
]


def build_foot_traffic(
    cfg: GeneratorConfig, world: World, events: pd.DataFrame, answer_key: dict | None
) -> pd.DataFrame:
    """One row per warehouse per full week of history. `events` is the clean history."""
    rng = np.random.default_rng([cfg.seed, 6])  # separate from every other random choice
    n_weeks = cfg.days // 7
    start = pd.Timestamp(cfg.start_date)
    week_of = ((events["event_time"] - start) // pd.Timedelta(days=7)).astype(int)
    dock = events[events["event_type"].isin(DOCK_EVENT_TYPES)].assign(week=week_of)
    dock_counts = dock.groupby(["warehouse_id", "week", "shift"]).size()
    theft_nights = _theft_nights_per_week(cfg, answer_key)
    staff = world.employees.groupby(["warehouse_id", "shift"]).size()

    rows = []
    for warehouse_id in world.warehouses["warehouse_id"]:
        for week in range(n_weeks):
            visits = {}
            for shift in SHIFTS:
                people = int(staff.get((warehouse_id, shift), 0))
                staff_visits = people * 7 * rng.uniform(*ATTENDANCE)
                outside = VISITORS_PER_DOCK_EVENT * dock_counts.get((warehouse_id, week, shift), 0)
                extra = 0.0
                if shift == "night":
                    nights = theft_nights.get((warehouse_id, week), 0)
                    extra = rng.poisson(THEFT_NIGHT_VISITS * nights) if nights else 0.0
                noise = rng.normal(1, ESTIMATE_NOISE[shift])
                estimate = (staff_visits + outside + extra) * noise
                visits[shift] = max(0.0, estimate)
            total = sum(visits.values())
            rows.append(
                {
                    "warehouse_id": warehouse_id,
                    "week_start": (cfg.start_date + timedelta(days=7 * week)),
                    "visits": int(round(total)),
                    **{
                        f"{shift}_share": round(visits[shift] / total, 4) if total else 0.0
                        for shift in SHIFTS
                    },
                }
            )
    return pd.DataFrame(rows, columns=FOOT_TRAFFIC_COLUMNS)


def _theft_nights_per_week(cfg: GeneratorConfig, answer_key: dict | None) -> dict:
    """{(warehouse_id, week): number of distinct nights with a theft} for the S1 scenario.
    A night belongs to the day it started on: a theft at 02:00 counts for the previous day."""
    s1 = next(
        (s for s in (answer_key or {}).get("scenarios", []) if s["scenario_id"] == "S1"), None
    )
    if s1 is None:
        return {}
    nights: dict[tuple[str, int], set[date]] = {}
    for incident in s1["incidents"]:
        when = pd.Timestamp(incident["time"])
        night = (when - pd.Timedelta(hours=12)).date()  # 02:00 belongs to the night before
        week = (night - cfg.start_date).days // 7
        nights.setdefault((s1["warehouse_id"], week), set()).add(night)
    return {key: len(days) for key, days in nights.items()}
