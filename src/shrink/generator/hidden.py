"""The secret fifth scenario, S5: return fraud (specs/agent.md, section 5.2; T30).

It exists to test the discovery agent honestly. The detection rules know four patterns; this is
a fifth that nothing in the project knows about. Its answer key is written to a separate file
that no agent tool can read, and no incident note mentions it.

What happens: one employee at one warehouse records customer returns that never happened. The
books say stock came back; the shelf disagrees; the next count comes up short. The fake returns
land on a handful of products that sell slowly, so "returns with no matching recent sales" is
the clue an analyst could find.

How it stays out of the way of the other four scenarios:
- It is added after the simulation, with its own random numbers (`default_rng([seed, 5])`), so
  every random choice of the main simulation, and so S1 to S4, stays exactly the same.
- It is placed at W4, where no other scenario leaves gaps, on a day-shift employee with no other
  part to play, and on mid-priced products (not the top 10% by price, so the "expensive
  products" rule is not triggered by it).
- Simplification: the main simulation's reorders do not see the fake returns. Only the recorded
  events (and so the Gold books) do, which is all the pipeline ever reads.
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
FAKE_RETURN_DAILY_CHANCE = 0.55
N_PRODUCTS = 8
DAY_SHIFT_MINUTES = (360, 840)  # 06:00 to 14:00


@dataclass(frozen=True)
class HiddenPlan:
    warehouse: int
    employee: str
    shift: str
    products: tuple[int, ...]  # list positions in world.products
    window: Window


def make_hidden_plan(cfg: GeneratorConfig, world: World) -> HiddenPlan:
    warehouse_id = world.warehouses["warehouse_id"].iloc[HIDDEN_WAREHOUSE]
    day_staff = world.employees[
        (world.employees["warehouse_id"] == warehouse_id) & (world.employees["shift"] == "day")
    ]
    if day_staff.empty:
        raise ValueError(f"The hidden scenario needs a day-shift employee at {warehouse_id}.")

    # Mid-priced, slow-selling products: skip the top 10% by price (the "expensive" band), then
    # take every 4th product going down the price list.
    by_price = world.products.sort_values(["unit_price", "product_id"], ascending=[False, True])
    skip = max(1, len(by_price) // 10) + 5
    chosen = by_price.index[skip : skip + 4 * N_PRODUCTS : 4]
    return HiddenPlan(
        warehouse=HIDDEN_WAREHOUSE,
        employee=day_staff["employee_id"].iloc[0],
        shift="day",
        products=tuple(sorted(int(i) for i in chosen)),
        # Spans both the development and held-out periods, and, like the others, runs to the end.
        window=_window(cfg, 0.3, UNTIL_THE_END),
    )


def fake_returns(cfg: GeneratorConfig, world: World, plan: HiddenPlan) -> pd.DataFrame:
    """The fake return events, in the generator's event columns (no event_id yet)."""
    rng = np.random.default_rng([cfg.seed, 5])  # separate from the main simulation's numbers
    warehouse_id = world.warehouses["warehouse_id"].iloc[plan.warehouse]
    docks = world.docks.loc[world.docks["warehouse_id"] == warehouse_id, "dock_id"].tolist()
    product_ids = world.products["product_id"].tolist()
    rows = []
    for day in range(plan.window.start_day, plan.window.end_day):
        if rng.random() >= FAKE_RETURN_DAILY_CHANCE:
            continue
        day_start = datetime.combine(cfg.start_date, time()) + timedelta(days=day)
        minute = int(rng.integers(*DAY_SHIFT_MINUTES))
        rows.append(
            {
                "event_time": day_start + timedelta(minutes=minute, seconds=int(rng.integers(60))),
                "event_type": "returned",
                "warehouse_id": warehouse_id,
                "product_id": product_ids[plan.products[int(rng.integers(len(plan.products)))]],
                "quantity": int(rng.integers(1, 4)),
                "employee_id": plan.employee,
                "shift": plan.shift,
                "dock_id": docks[int(rng.integers(len(docks)))],
                "transfer_id": None,
                "scenario_id": SCENARIO_ID,
            }
        )
    return pd.DataFrame(rows)


def build_hidden_key(cfg: GeneratorConfig, world: World, plan: HiddenPlan, events) -> dict:
    """The secret answer key. `events` has event ids and the internal scenario_id column."""
    product_ids = world.products["product_id"].tolist()
    price = dict(zip(world.products["product_id"], world.products["unit_price"], strict=True))
    fakes = events[events["scenario_id"] == SCENARIO_ID]
    incidents = [
        {
            "event_id": row.event_id,
            "time": row.event_time.isoformat(),
            "product_id": row.product_id,
            "units": int(row.quantity),
        }
        for row in fakes.itertuples(index=False)
    ]
    first, last = plan.window.dates(cfg.start_date)
    return {
        "seed": cfg.seed,
        "scenarios": [
            {
                "scenario_id": SCENARIO_ID,
                "type": "return_fraud",
                "description": "One employee records customer returns that never happened, so "
                "the books show stock the shelf does not have.",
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
