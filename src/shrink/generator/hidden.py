"""The secret fifth scenario, S5: truck over-loading (specs/agent.md, section 5.2; T30, T54).

It exists to test the discovery agent honestly. The detection rules know four patterns; this is
a fifth that nothing in the project knows about. Its answer key is written to a separate file
that no agent tool can read, and no incident note mentions it.

What happens: one evening-shift loader at W4 works with an outside driver. This loader handles
the evening shipments of a handful of products, and on most of them puts a few extra units on
the truck while recording only the ordered quantity. The books say 20 left; 24 really did. The
shelf is now short of units the books still count, so the next stock count comes up short.

The clue an analyst could find: the products that keep coming up short are the ones this one
loader ships in the evening; the same products shipped by colleagues on the day shift are fine;
and the gaps grow with how much this loader ships. None of the four detection patterns looks at
outgoing shipments, so detection labels these losses "unexplained".

How it is planted, and how it stays out of the way of the other four scenarios:
- It works on the finished events, after the main simulation, with its own random numbers
  (`default_rng([seed, 5])`), so every random choice of the main simulation, and so S1 to S4,
  stays exactly the same.
- It adds no events. It changes two things: who handled those evening shipments (the loader),
  and every later count of an affected product, which is lowered by the units stolen so far
  (the shelf really holds that much less).
- It is placed at W4, where no other scenario leaves gaps, and on mid-priced products (not the
  top 10% by price, so the "expensive products" rule is not triggered by it).
- Simplification: the main simulation's reorders and sales do not see the stolen units. Only the
  recorded events (and so the Gold books) do, which is all the pipeline ever reads.

Before T54 this scenario was return fraud: fake customer returns. It was replaced because a
warehouse employee gains nothing from fake returns alone, so the story had no motive.
"""

from dataclasses import dataclass
from datetime import datetime, time, timedelta

import numpy as np
import pandas as pd

from shrink.generator.config import GeneratorConfig
from shrink.generator.scenarios import UNTIL_THE_END, Window, _window
from shrink.generator.world import World

SCENARIO_ID = "S5"
HIDDEN_WAREHOUSE = 3  # W4
N_PRODUCTS = 8
OVERLOAD_CHANCE = 0.85  # how often the loader puts extra units on one of these shipments
EXTRA_UNITS = (1, 5)  # 1 to 4 extra units each time (the upper bound is not included)
MIN_LEFT = 1  # the loader never takes the shelf's last unit, so later counts stay above zero


@dataclass(frozen=True)
class HiddenPlan:
    warehouse: int
    employee: str  # the loader
    shift: str
    products: tuple[int, ...]  # list positions in world.products
    window: Window


def make_hidden_plan(cfg: GeneratorConfig, world: World) -> HiddenPlan:
    warehouse_id = world.warehouses["warehouse_id"].iloc[HIDDEN_WAREHOUSE]
    evening_staff = world.employees[
        (world.employees["warehouse_id"] == warehouse_id) & (world.employees["shift"] == "evening")
    ]
    if evening_staff.empty:
        raise ValueError(f"The hidden scenario needs an evening-shift employee at {warehouse_id}.")

    # Mid-priced products: skip the top 10% by price (the "expensive" band), then take every
    # 4th product going down the price list.
    by_price = world.products.sort_values(["unit_price", "product_id"], ascending=[False, True])
    skip = max(1, len(by_price) // 10) + 5
    chosen = by_price.index[skip : skip + 4 * N_PRODUCTS : 4]
    return HiddenPlan(
        warehouse=HIDDEN_WAREHOUSE,
        employee=evening_staff["employee_id"].iloc[0],
        shift="evening",
        products=tuple(sorted(int(i) for i in chosen)),
        # Spans both the development and held-out periods, and, like the others, runs to the
        # last history day, so live days carry no new loss.
        window=_window(cfg, 0.3, UNTIL_THE_END),
    )


def overload_shipments(
    cfg: GeneratorConfig, world: World, plan: HiddenPlan, events: pd.DataFrame
) -> dict[int, int]:
    """Plant the scenario in `events` (changed in place). Returns the stolen units per shipment,
    keyed by the shipment's `_row` number, for the answer key.

    1. The loader becomes the employee on the evening shipments of the chosen products at the
       warehouse, inside the window.
    2. On most of those shipments, a few extra units leave without being recorded.
    3. Every later count of that product is lowered by the units stolen before it.
    """
    rng = np.random.default_rng([cfg.seed, 5])  # separate from the main simulation's numbers
    warehouse_id = world.warehouses["warehouse_id"].iloc[plan.warehouse]
    product_ids = {world.products["product_id"].iloc[p] for p in plan.products}
    start = datetime.combine(cfg.start_date, time())
    day = (events["event_time"] - start) // timedelta(days=1)

    shipments = events[
        (events["event_type"] == "shipped")
        & (events["warehouse_id"] == warehouse_id)
        & events["product_id"].isin(product_ids)
        & (events["shift"] == plan.shift)
        & (day >= plan.window.start_day)
        & (day < plan.window.end_day)
    ].sort_values(["event_time", "_row"], kind="stable")

    # Every count of each product, before any change: (time, units really on the shelf).
    counts = events[
        (events["event_type"] == "counted")
        & (events["warehouse_id"] == warehouse_id)
        & events["product_id"].isin(product_ids)
    ]
    honest_counts: dict[str, list[tuple[datetime, int]]] = {p: [] for p in product_ids}
    for when, product, quantity in zip(
        counts["event_time"], counts["product_id"], counts["quantity"], strict=True
    ):
        honest_counts[product].append((when, int(quantity)))

    stolen: dict[int, int] = {}
    thefts: dict[str, list[tuple[datetime, int]]] = {p: [] for p in product_ids}
    for index, row in shipments.iterrows():
        events.at[index, "employee_id"] = plan.employee
        if rng.random() < OVERLOAD_CHANCE:
            wanted = int(rng.integers(*EXTRA_UNITS))
            # The loader can only take units the shelf really has. The main simulation does not
            # know about the theft, so check every later count: after all thefts so far plus
            # this one, at least MIN_LEFT units must still be there. (Without this, counts would
            # hit zero and the gaps would no longer add up to the answer key.)
            product = row["product_id"]
            taken = sum(units for _, units in thefts[product])
            later = [qty for when, qty in honest_counts[product] if when > row["event_time"]]
            room = min(later) - taken - MIN_LEFT if later else wanted
            units = min(wanted, room)
            if units > 0:
                stolen[int(row["_row"])] = units
                events.at[index, "scenario_id"] = SCENARIO_ID
                thefts[product].append((row["event_time"], units))

    # The shelf now holds less than the books think: lower every later count of each product.
    for index, row in counts.iterrows():
        gone = sum(units for when, units in thefts[row["product_id"]] if when < row["event_time"])
        if gone:
            events.at[index, "quantity"] = int(row["quantity"]) - gone
    return stolen


def build_hidden_key(
    cfg: GeneratorConfig, world: World, plan: HiddenPlan, events, stolen: dict[int, int]
) -> dict:
    """The secret answer key. `events` has event ids and the internal `_row` column. Each
    incident is one over-loaded shipment: when the units left, and how many extra."""
    product_ids = world.products["product_id"].tolist()
    price = dict(zip(world.products["product_id"], world.products["unit_price"], strict=True))
    shipments = events[events["_row"].isin(stolen)].sort_values("event_time", kind="stable")
    # zip over the columns: itertuples() would rename "_row" (names starting with "_" are not
    # allowed as tuple field names).
    incidents = [
        {
            "event_id": event_id,
            "time": event_time.isoformat(),
            "product_id": product_id,
            "units": stolen[int(row)],
        }
        for event_id, event_time, product_id, row in zip(
            shipments["event_id"],
            shipments["event_time"],
            shipments["product_id"],
            shipments["_row"],
            strict=True,
        )
    ]
    first, last = plan.window.dates(cfg.start_date)
    return {
        "seed": cfg.seed,
        "scenarios": [
            {
                "scenario_id": SCENARIO_ID,
                "type": "truck_overloading",
                "description": "One evening-shift loader puts extra units on outgoing trucks for "
                "an outside driver and records only the ordered quantity, so the shelf holds less "
                "than the books.",
                "warehouse_id": world.warehouses["warehouse_id"].iloc[plan.warehouse],
                "employee_id": plan.employee,
                "shift": plan.shift,
                "product_ids": [product_ids[p] for p in plan.products],
                "start_date": first,
                "end_date": last,
                "units_lost": sum(i["units"] for i in incidents),
                "value_lost": round(sum(price[i["product_id"]] * i["units"] for i in incidents), 2),
                "incidents": incidents,
            }
        ],
    }
