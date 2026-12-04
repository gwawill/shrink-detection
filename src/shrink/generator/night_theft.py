"""S1, quiet insider theft on the night shift (spec.md section 11, FR-48; T67).

What happens: one night-shift employee at W3 slips stock out of the building. On about one night
in three they take one unit of something, sometimes two. They start cautious and grow bolder, so
two-unit nights become more common over time. In all it comes to roughly 60 to 120 units over
the window: a small, steady loss that hides among normal counting noise, which is what real
insider theft looks like. (Before T67, S1 took about 540 expensive units in four months, far
more than anyone could take unnoticed.)

What they take: things that are easy to hide, carry and resell. The choice leans towards shoes
and accessories, sometimes falls on tops and bottoms, and rarely on bulky equipment. Price
matters a little (a dearer item is worth a bit more risk), but it is one factor, not the rule.

What it leaves behind: nothing is recorded. The shelf simply holds less than the books say, so
the next count of that product comes up a unit or two short. The employee works the night shift
every day alongside colleagues, so the data can point to W3 and its product mix, but not to one
person. Only the answer key names them.

How it is planted, and how it stays out of the way of the other scenarios:
- Like S5 and S6, it works on the finished events, after the main simulation, with its own
  random numbers (`default_rng([seed, 1])`). It is planted last, after S6, so switching it on or
  off changes nothing about S2 to S6.
- It adds no events. It lowers every later count of a product by the units taken so far.
- It never takes the shelf's last unit (as the counts show it), so the gaps add up exactly to
  the answer key.
- It only happens on history nights, so the live days carry no planted loss.
"""

from datetime import datetime, time, timedelta

import numpy as np
import pandas as pd

from shrink.generator.config import GeneratorConfig
from shrink.generator.scenarios import UNTIL_THE_END, Window, _window
from shrink.generator.world import World

SCENARIO_ID = "S1"
THEFT_WAREHOUSE = 2  # W3
THEFT_SHIFT = "night"
WINDOW_START = 0.1  # the theft starts a tenth of the way into the history and keeps going
NIGHTLY_CHANCE = 1 / 3  # about one night in three
# The chance of taking two units instead of one grows from the first night to the last.
TWO_UNIT_CHANCE = (0.2, 0.9)
NIGHT = (1320, 1740)  # the night shift: 22:00 to 05:00 the next morning, in minutes
MIN_LEFT = 1  # never take the shelf's last unit

# How much each category tempts an insider: small, easy-to-sell things most, bulky things least.
CATEGORY_LEAN = {
    "running shoes": 3.0,
    "basketball shoes": 3.0,
    "lifestyle shoes": 3.0,
    "accessories": 3.0,
    "tops": 1.0,
    "bottoms": 1.0,
    "equipment": 0.2,
}


def theft_window(cfg: GeneratorConfig) -> Window:
    return _window(cfg, WINDOW_START, UNTIL_THE_END)


def theft_employee(world: World) -> str:
    """The first night-shift employee at W3, by id."""
    warehouse_id = world.warehouses["warehouse_id"].iloc[THEFT_WAREHOUSE]
    night = world.employees[
        (world.employees["warehouse_id"] == warehouse_id)
        & (world.employees["shift"] == THEFT_SHIFT)
    ]
    if night.empty:
        raise ValueError(f"Planting S1 needs at least one night-shift employee at {warehouse_id}.")
    return sorted(night["employee_id"])[0]


def temptation(world: World) -> np.ndarray:
    """How likely each product is to be picked on a theft night (sums to 1). The category lean,
    times the square root of the price: dearer is a little more tempting, not much more."""
    lean = world.products["category"].map(CATEGORY_LEAN).fillna(1.0).to_numpy()
    weights = lean * np.sqrt(world.products["unit_price"].to_numpy())
    return weights / weights.sum()


def plant_night_theft(cfg: GeneratorConfig, world: World, events: pd.DataFrame) -> list[dict]:
    """Plant the thefts in `events` (changed in place: later counts are lowered). Returns the
    thefts in time order: {"time", "product_id", "units"}."""
    rng = np.random.default_rng([cfg.seed, 1])  # separate from every other random choice
    warehouse_id = world.warehouses["warehouse_id"].iloc[THEFT_WAREHOUSE]
    products = world.products["product_id"].tolist()
    weights = temptation(world)
    window = theft_window(cfg)
    start = datetime.combine(cfg.start_date, time())

    here = events[(events["event_type"] == "counted") & (events["warehouse_id"] == warehouse_id)]
    # Every count of each product at W3, as the events stand now: (time, units on the shelf).
    shelf: dict[str, list[tuple[datetime, int]]] = {}
    for when, product, quantity in zip(
        here["event_time"], here["product_id"], here["quantity"], strict=True
    ):
        shelf.setdefault(product, []).append((when, int(quantity)))

    thefts: list[dict] = []
    taken: dict[str, int] = {}
    nights = window.end_day - window.start_day
    for day in range(window.start_day, window.end_day):
        # Draw everything for the night first, so the random numbers do not depend on the shelf.
        happens = rng.random() < NIGHTLY_CHANCE
        progress = (day - window.start_day) / max(1, nights - 1)
        two_chance = TWO_UNIT_CHANCE[0] + progress * (TWO_UNIT_CHANCE[1] - TWO_UNIT_CHANCE[0])
        units = 1 + int(rng.random() < two_chance)
        product = products[int(rng.choice(len(products), p=weights))]
        minute, second = int(rng.integers(*NIGHT)), int(rng.integers(60))
        if not happens:
            continue
        when = start + timedelta(days=day, minutes=minute, seconds=second)
        # Thefts come in time order, so every earlier loss of this product is also before every
        # later count: each later count must keep MIN_LEFT units after all of them plus this one.
        later = [qty for at, qty in shelf.get(product, []) if at > when]
        if not later:
            continue  # no count would ever see it
        units = min(units, min(later) - taken.get(product, 0) - MIN_LEFT)
        if units <= 0:
            continue
        taken[product] = taken.get(product, 0) + units
        thefts.append({"time": when, "product_id": product, "units": units})

    # The shelf now holds less than the books think: lower every later count.
    for index, row in here.iterrows():
        gone = sum(
            t["units"]
            for t in thefts
            if t["product_id"] == row["product_id"] and t["time"] < row["event_time"]
        )
        if gone:
            events.at[index, "quantity"] = int(row["quantity"]) - gone
    return thefts


def build_night_theft_key(cfg: GeneratorConfig, world: World, thefts: list[dict]) -> dict:
    """The S1 entry for the answer key."""
    price = dict(zip(world.products["product_id"], world.products["unit_price"], strict=True))
    first, last = theft_window(cfg).dates(cfg.start_date)
    incidents = [
        {"time": t["time"].isoformat(), "product_id": t["product_id"], "units": t["units"]}
        for t in thefts
    ]
    return {
        "scenario_id": SCENARIO_ID,
        "type": "night_theft",
        "description": "A night-shift employee takes a unit or two of small, easy-to-sell "
        "products on about one night in three, with nothing recorded.",
        "warehouse_id": world.warehouses["warehouse_id"].iloc[THEFT_WAREHOUSE],
        "shift": THEFT_SHIFT,
        "employee_id": theft_employee(world),
        "product_ids": sorted({t["product_id"] for t in thefts}),
        "start_date": first,
        "end_date": last,
        "units_lost": sum(t["units"] for t in thefts),
        "value_lost": round(sum(price[t["product_id"]] * t["units"] for t in thefts), 2),
        "incidents": incidents,
    }
