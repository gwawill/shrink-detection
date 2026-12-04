"""Planted shrink scenarios (FR-2) and the answer key that describes them.

Each scenario changes the true stock and the book stock in a different way, which is what makes
each one look different to the detection steps later:

S1 night theft          true stock drops, nothing recorded         -> gaps at counts
                        (planted after the simulation: see `night_theft.py`)
S2 fraudulent write-off true and book drop, recorded as "damage"   -> no gap; odd adjustments
S3 transfer leakage     fewer units arrive than were sent          -> sent > received
S4 bad receiving        more recorded as received than arrived     -> gaps at counts

Everything here is chosen from the world without randomness, so the plan is easy to read in the
answer key. The day-to-day randomness happens in `events.py`.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

import pandas as pd

from shrink.generator.config import GeneratorConfig
from shrink.generator.world import World

# How strong each scenario is. (S1's settings are in `night_theft.py`.)
# S2 (T68): on about 15% of their evening shifts the fraudster writes off one item as damaged,
# 1 or 2 units, which puts them at about 2 to 3 times the median of honest colleagues.
FRAUD_SHIFT_CHANCE = 0.15
FRAUD_UNITS = (1, 3)  # 1 or 2 units (the upper bound is not included)
EXTRA_TRANSFER_CHANCE = 0.5  # daily chance of an extra W1 -> W4 transfer in the window
BAD_RECEIPT_CHANCE = 0.3  # chance a delivery at the bad dock is over-recorded


@dataclass(frozen=True)
class Window:
    """A range of simulation days. `end_day` is not included."""

    start_day: int
    end_day: int

    def contains(self, day: int) -> bool:
        return self.start_day <= day < self.end_day

    def dates(self, start: date) -> tuple[str, str]:
        first = start + timedelta(days=self.start_day)
        last = start + timedelta(days=self.end_day - 1)
        return first.isoformat(), last.isoformat()


def _window(cfg: GeneratorConfig, start: float, end: float) -> Window:
    return Window(int(cfg.days * start), int(cfg.days * end))


# Every scenario starts at its own time but keeps going until the last history day. They used
# to stop between days 144 and 162 of 180, which left the risk model's test month (the last full
# month) with almost no loss to predict: no method could foresee a pattern switching off (T37).
# Live days stay free of planted loss, so the answer keys cover the history only.
UNTIL_THE_END = 1.0


@dataclass(frozen=True)
class ShrinkPlan:
    """Who, where and when for each scenario. Warehouses and products are list positions."""

    fraud_warehouse: int
    fraud_employee: str
    fraud_shift: str
    fraud_window: Window

    leak_from: int
    leak_to: int
    leak_window: Window

    dock_warehouse: int
    bad_dock: str
    dock_window: Window


def make_plan(cfg: GeneratorConfig, world: World) -> ShrinkPlan:
    if cfg.n_warehouses < 5:
        raise ValueError("Planting shrink needs at least 5 warehouses (W1 to W5).")

    # S2: the first evening-shift employee at W2.
    evening_w2 = world.employees[
        (world.employees["warehouse_id"] == "W2") & (world.employees["shift"] == "evening")
    ]
    if evening_w2.empty:
        raise ValueError("Planting shrink needs at least one evening-shift employee at W2.")
    fraud_employee = evening_w2["employee_id"].iloc[0]

    return ShrinkPlan(
        fraud_warehouse=1,
        fraud_employee=fraud_employee,
        fraud_shift="evening",
        fraud_window=_window(cfg, 0.2, UNTIL_THE_END),
        leak_from=0,
        leak_to=3,
        leak_window=_window(cfg, 0.15, UNTIL_THE_END),
        dock_warehouse=4,
        bad_dock="W5-D2",
        dock_window=_window(cfg, 0.1, UNTIL_THE_END),
    )


@dataclass
class ShrinkLog:
    """What actually happened during the simulation, filled in by `events.py`."""

    # transfer id -> (product position, units sent, units that arrived)
    leaks: dict[str, tuple[int, int, int]] = field(default_factory=dict)
    # row number of an over-recorded "received" event -> units that really arrived
    short_receipts: dict[int, int] = field(default_factory=dict)


def build_answer_key(
    cfg: GeneratorConfig,
    world: World,
    plan: ShrinkPlan,
    log: ShrinkLog,
    events: pd.DataFrame,
    row_to_event_id: dict[int, str],
) -> dict:
    """Describe S2 to S4: where, when, who, and exactly how many units were lost. (S1 is added
    by `night_theft.build_night_theft_key`, S6 by `break_ins.build_break_in_key`.)

    `events` still has its internal `scenario_id` and `_row` columns at this point.
    """
    warehouses = world.warehouses["warehouse_id"].tolist()
    products = world.products["product_id"].tolist()
    price = dict(zip(world.products["product_id"], world.products["unit_price"], strict=True))

    def value(pairs) -> float:
        return round(sum(price[p] * units for p, units in pairs), 2)

    # S2: fraudulent write-offs.
    fraud = events[events["scenario_id"] == "S2"]
    fraud_rows = [
        {"event_id": r.event_id, "product_id": r.product_id, "units": -r.quantity}
        for r in fraud.itertuples(index=False)
    ]
    first, last = plan.fraud_window.dates(cfg.start_date)
    s2 = {
        "scenario_id": "S2",
        "type": "fraudulent_adjustments",
        "description": "One employee writes off stock as damaged when nothing was damaged, "
        "hiding the loss in the books.",
        "warehouse_id": warehouses[plan.fraud_warehouse],
        "employee_id": plan.fraud_employee,
        "shift": plan.fraud_shift,
        "start_date": first,
        "end_date": last,
        "units_lost": sum(r["units"] for r in fraud_rows),
        "value_lost": value((r["product_id"], r["units"]) for r in fraud_rows),
        "incidents": fraud_rows,
    }

    # S3: transfer leakage.
    leaks = [
        {
            "transfer_id": tid,
            "product_id": products[p],
            "units_sent": sent,
            "units_received": arrived,
        }
        for tid, (p, sent, arrived) in sorted(log.leaks.items())
    ]
    first, last = plan.leak_window.dates(cfg.start_date)
    s3 = {
        "scenario_id": "S3",
        "type": "transfer_leakage",
        "description": "Transfers from one warehouse to another lose units on the way; "
        "the receiver records fewer than were sent.",
        "from_warehouse_id": warehouses[plan.leak_from],
        "to_warehouse_id": warehouses[plan.leak_to],
        "start_date": first,
        "end_date": last,
        "units_lost": sum(i["units_sent"] - i["units_received"] for i in leaks),
        "value_lost": value(
            (i["product_id"], i["units_sent"] - i["units_received"]) for i in leaks
        ),
        "incidents": leaks,
    }

    # S4: bad receiving at one dock.
    receipts = []
    for row, arrived in sorted(log.short_receipts.items()):
        event = events[events["_row"] == row].iloc[0]
        receipts.append(
            {
                "event_id": row_to_event_id[row],
                "product_id": event["product_id"],
                "units_recorded": int(event["quantity"]),
                "units_arrived": arrived,
            }
        )
    first, last = plan.dock_window.dates(cfg.start_date)
    s4 = {
        "scenario_id": "S4",
        "type": "receiving_errors",
        "description": "Deliveries at one dock are recorded as more than actually arrived.",
        "warehouse_id": warehouses[plan.dock_warehouse],
        "dock_id": plan.bad_dock,
        "start_date": first,
        "end_date": last,
        "units_lost": sum(i["units_recorded"] - i["units_arrived"] for i in receipts),
        "value_lost": value(
            (i["product_id"], i["units_recorded"] - i["units_arrived"]) for i in receipts
        ),
        "incidents": receipts,
    }

    return {
        "seed": cfg.seed,
        "start_date": cfg.start_date.isoformat(),
        "days": cfg.days,
        "scenarios": [s2, s3, s4],
    }
