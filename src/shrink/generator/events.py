"""Simulate day-by-day stock events for every warehouse and product.

For each warehouse and product we track two numbers:
- true stock: what is really on the shelf.
- book stock: what the system believes. It moves with every recorded event, and is reset to the
  counted number after each count, the way a real business corrects its books.

Reorders are decided from the book stock, because a real system cannot see the true stock.

With `plant_shrink` off, the world is honest: the only difference between book and true stock is
small counting noise. With it on, the four scenarios from `scenarios.py` are mixed in, and a log
of exactly what they did is kept for the answer key.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, time, timedelta

import numpy as np
import pandas as pd

from shrink.generator.background import build_background_key, steal_in_background
from shrink.generator.config import GeneratorConfig
from shrink.generator.hidden import build_hidden_key, make_hidden_plan, overload_shipments
from shrink.generator.scenarios import (
    BAD_RECEIPT_CHANCE,
    EXTRA_TRANSFER_CHANCE,
    FRAUD_ADJUSTMENTS_PER_DAY,
    THEFT_NIGHTLY_CHANCE,
    ShrinkLog,
    ShrinkPlan,
    build_answer_key,
    make_plan,
)
from shrink.generator.world import World
from shrink.shared.events import EVENT_TYPES, STOCK_SIGN
from shrink.shared.position import BUSINESS_DAY_STARTS_AT

__all__ = ["EVENT_COLUMNS", "EVENT_TYPES", "STOCK_SIGN", "SimulationStats", "simulate_events"]

# Shift windows in minutes after midnight of an operating day. The night shift runs past
# midnight, so its minutes go above 1440 (24 hours). Every operating day therefore runs from
# 06:00 to 05:00 the next morning.
SHIFT_WINDOWS = {"day": (360, 840), "evening": (840, 1320), "night": (1320, 1740)}
OPENING_COUNT_MINUTE = 300  # 05:00 on day 0
FULL_COUNT_MINUTE = 330  # 05:30, after the previous night shift ended at 05:00

# How likely each shift is to be picked for an event that can happen at any time.
ANY_SHIFT_WEIGHTS = (("day", 0.5), ("evening", 0.35), ("night", 0.15))

# Event types that go through a loading dock.
DOCK_EVENTS = {"received", "shipped", "transferred_in", "transferred_out", "returned"}

EVENT_COLUMNS = [
    "event_id",
    "event_time",
    "event_type",
    "warehouse_id",
    "product_id",
    "quantity",
    "employee_id",
    "shift",
    "dock_id",
    "transfer_id",
]
# Extra columns used only while building the answer key, then dropped.
_INTERNAL_COLUMNS = ["scenario_id", "_row"]


@dataclass
class SimulationStats:
    """Facts about the run that are not visible in the events themselves."""

    miscounts: int = 0


@dataclass
class _Planned:
    """An event planned for one warehouse and product on one day, before it is applied."""

    minute: int
    second: int
    seq: int
    kind: str
    shift: str
    qty: int = 0
    transfer_id: str | None = None
    opening: bool = False
    employee: str | None = None  # forced employee; otherwise one is picked from the shift
    destination: int | None = None  # forced transfer destination
    scenario: str | None = None


def daily_demand(prices: np.ndarray) -> np.ndarray:
    """Average units per day (sales plus shipments). Cheaper products move faster."""
    return np.clip(6.0 * (40.0 / prices) ** 0.6, 0.3, 12.0)


def simulate_events(
    cfg: GeneratorConfig, world: World, rng: np.random.Generator
) -> tuple[pd.DataFrame, pd.DataFrame, SimulationStats, dict | None, dict | None]:
    """Return the history events, the live events (the `live_days` after the history), run
    statistics, the answer key (None when no shrink is planted), and the secret answer key for
    the hidden scenario (None unless `plant_hidden`)."""
    warehouses = world.warehouses["warehouse_id"].tolist()
    products = world.products["product_id"].tolist()
    n_w, n_p = len(warehouses), len(products)
    if cfg.spot_counts_per_warehouse > n_p:
        raise ValueError("spot_counts_per_warehouse cannot be more than n_products.")

    prices = world.products["unit_price"].to_numpy()
    demand = daily_demand(prices)
    # 60 percent of demand is store sales, 40 percent is bulk shipments.
    sale_events_per_day = demand * 0.6 / 1.5  # each sale is 1.5 units on average
    shipment_mean_qty = np.maximum(demand * 0.4 / cfg.shipment_rate, 1.0)
    order_up_to = np.ceil(demand * 21).astype(int) + 5  # about three weeks of stock
    reorder_point = np.ceil(demand * 7).astype(int) + 2  # reorder below about one week

    shrink: ShrinkPlan | None = make_plan(cfg, world) if cfg.plant_shrink else None
    log = ShrinkLog()
    fraud_weights = prices / prices.sum()  # the fraudster favours expensive products

    staff = _staff_by_warehouse_and_shift(world)
    docks = {
        w: world.docks.loc[world.docks["warehouse_id"] == w, "dock_id"].tolist() for w in warehouses
    }

    true_stock = [
        [int(order_up_to[p] * rng.uniform(0.5, 1.0)) for p in range(n_p)] for _ in warehouses
    ]
    book_stock = [[0] * n_p for _ in warehouses]
    on_order = [[0] * n_p for _ in warehouses]

    # Things scheduled for a future day, keyed by (day, warehouse index, product index).
    incoming_orders: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    incoming_transfers: dict[tuple[int, int, int], list[tuple]] = defaultdict(list)
    due_returns: dict[tuple[int, int, int], list[int]] = defaultdict(list)

    stats = SimulationStats()
    rows: list[tuple] = []
    transfer_counter = 0
    # The simulation runs past the history into the live days, so the live events continue the
    # same stock balances. The planted scenarios stay tied to the history days.
    horizon = cfg.days + cfg.live_days

    def record(day_start, item, w, p, kind, qty, transfer_id=None, dock=None, scenario=None):
        """Write one event row and return its row number."""
        event_time = day_start + timedelta(minutes=item.minute, seconds=item.second)
        shift_staff = staff[w][item.shift]
        employee = item.employee or shift_staff[int(rng.integers(len(shift_staff)))]
        if kind in DOCK_EVENTS and dock is None:
            dock = _pick(rng, docks[warehouses[w]])
        rows.append(
            (
                event_time,
                kind,
                warehouses[w],
                products[p],
                int(qty),
                employee,
                item.shift,
                dock if kind in DOCK_EVENTS else None,
                transfer_id,
                scenario or item.scenario,
                len(rows),
            )
        )
        return len(rows) - 1

    for d in range(horizon):
        day_start = datetime.combine(cfg.start_date, time()) + timedelta(days=d)
        full_count_today = d > 0 and d % cfg.full_count_every_days == 0

        # Draw the day's random activity for every warehouse and product at once.
        sales_today = rng.poisson(sale_events_per_day, size=(n_w, n_p))
        ship_today = rng.random((n_w, n_p)) < cfg.shipment_rate
        ship_qty = rng.poisson(shipment_mean_qty, size=(n_w, n_p)) + 1
        transfer_today = rng.random((n_w, n_p)) < cfg.transfer_rate
        damage_today = rng.random((n_w, n_p)) < cfg.damage_rate
        spot_today = [
            set()
            if full_count_today or d == 0
            else {
                int(i) for i in rng.choice(n_p, size=cfg.spot_counts_per_warehouse, replace=False)
            }
            for _ in warehouses
        ]

        # The day's planted shrink: which products get stolen, faked or leaked today.
        theft_today: set[int] = set()
        fraud_today: dict[int, int] = defaultdict(int)
        extra_transfer_product: int | None = None
        if shrink and shrink.theft_window.contains(d):
            hits = rng.random(len(shrink.theft_products)) < THEFT_NIGHTLY_CHANCE
            theft_today = {p for p, hit in zip(shrink.theft_products, hits, strict=True) if hit}
        if shrink and shrink.fraud_window.contains(d):
            for p in rng.choice(
                n_p, size=int(rng.poisson(FRAUD_ADJUSTMENTS_PER_DAY)), p=fraud_weights
            ):
                fraud_today[int(p)] += 1
        if shrink and shrink.leak_window.contains(d) and rng.random() < EXTRA_TRANSFER_CHANCE:
            extra_transfer_product = int(rng.integers(n_p))

        for w in range(n_w):
            for p in range(n_p):
                todo: list[_Planned] = []
                if d == 0:
                    _add(todo, rng, "counted", "night", OPENING_COUNT_MINUTE, opening=True)
                if full_count_today:
                    _add(todo, rng, "counted", "night", FULL_COUNT_MINUTE)
                for qty in incoming_orders.pop((d, w, p), []):
                    _add(todo, rng, "received", "day", qty=qty)
                for qty, transfer_id, scenario in incoming_transfers.pop((d, w, p), []):
                    _add(
                        todo,
                        rng,
                        "transferred_in",
                        "day",
                        qty=qty,
                        transfer_id=transfer_id,
                        scenario=scenario,
                    )
                for qty in due_returns.pop((d, w, p), []):
                    _add(todo, rng, "returned", qty=qty)
                for _ in range(int(sales_today[w, p])):
                    _add(todo, rng, "sold", qty=1 + int(rng.poisson(0.5)))
                if ship_today[w, p]:
                    shift = "day" if rng.random() < 0.6 else "evening"
                    _add(todo, rng, "shipped", shift, qty=int(ship_qty[w, p]))
                if transfer_today[w, p]:
                    _add(todo, rng, "transferred_out", "day")
                if damage_today[w, p]:
                    _add(todo, rng, "adjusted", qty=int(rng.integers(1, 3)))
                if p in spot_today[w]:
                    _add(todo, rng, "counted")

                if shrink:
                    if w == shrink.theft_warehouse and p in theft_today:
                        _add(todo, rng, "theft", "night", qty=1 + int(rng.random() < 0.3))
                    if w == shrink.fraud_warehouse:
                        for _ in range(fraud_today.get(p, 0)):
                            _add(
                                todo,
                                rng,
                                "fraud_adjusted",
                                shrink.fraud_shift,
                                qty=int(rng.integers(1, 4)),
                                employee=shrink.fraud_employee,
                                scenario="S2",
                            )
                    if w == shrink.leak_from and p == extra_transfer_product:
                        _add(todo, rng, "transferred_out", "day", destination=shrink.leak_to)

                todo.sort(key=lambda item: (item.minute, item.second, item.seq))

                for item in todo:
                    true = true_stock[w][p]

                    if item.kind == "counted":
                        counted = true
                        if not item.opening and rng.random() < cfg.miscount_rate:
                            error = int(rng.integers(1, cfg.max_miscount + 1))
                            counted = max(0, true + (error if rng.random() < 0.5 else -error))
                            if counted != true:
                                stats.miscounts += 1
                        book_stock[w][p] = counted
                        record(day_start, item, w, p, "counted", counted)

                    elif item.kind == "received":
                        dock = _pick(rng, docks[warehouses[w]])
                        arrived, scenario = item.qty, None
                        if (
                            shrink
                            and w == shrink.dock_warehouse
                            and dock == shrink.bad_dock
                            and shrink.dock_window.contains(d)
                            and item.qty >= 2
                            and rng.random() < BAD_RECEIPT_CHANCE
                        ):
                            # S4: the books say item.qty arrived, but fewer really did.
                            short = max(1, round(item.qty * rng.uniform(0.02, 0.05)))
                            arrived, scenario = item.qty - short, "S4"
                        true_stock[w][p] += arrived
                        book_stock[w][p] += item.qty
                        on_order[w][p] -= item.qty
                        row = record(
                            day_start,
                            item,
                            w,
                            p,
                            "received",
                            item.qty,
                            dock=dock,
                            scenario=scenario,
                        )
                        if scenario:
                            log.short_receipts[row] = arrived

                    elif item.kind in ("transferred_in", "returned"):
                        true_stock[w][p] += item.qty
                        book_stock[w][p] += item.qty
                        record(day_start, item, w, p, item.kind, item.qty, item.transfer_id)

                    elif item.kind in ("sold", "shipped"):
                        qty = min(item.qty, true)  # cannot sell or ship what is not there
                        if qty == 0:
                            continue
                        true_stock[w][p] -= qty
                        book_stock[w][p] -= qty
                        record(day_start, item, w, p, item.kind, qty)
                        if item.kind == "sold" and rng.random() < cfg.return_rate:
                            lag = int(rng.integers(1, 11))
                            if d + lag < horizon:
                                due_returns[(d + lag, w, p)].append(int(rng.integers(1, qty + 1)))

                    elif item.kind == "transferred_out":
                        if true < 5:
                            continue
                        qty = max(1, int(true * rng.uniform(0.1, 0.3)))
                        if item.destination is not None:
                            destination = item.destination
                        else:
                            other = int(rng.integers(n_w - 1))
                            destination = other if other < w else other + 1
                        transfer_counter += 1
                        transfer_id = f"TR{transfer_counter:06d}"
                        lag = int(rng.integers(1, 4))
                        arrives = d + lag < horizon

                        # S3: transfers on the leaky route lose some units on the way.
                        arrived, scenario = qty, None
                        if (
                            shrink
                            and arrives
                            and w == shrink.leak_from
                            and destination == shrink.leak_to
                            and shrink.leak_window.contains(d)
                            and qty >= 2
                        ):
                            leak = max(1, round(qty * rng.uniform(0.1, 0.3)))
                            arrived, scenario = qty - leak, "S3"
                            log.leaks[transfer_id] = (p, qty, arrived)

                        true_stock[w][p] -= qty
                        book_stock[w][p] -= qty
                        record(
                            day_start,
                            item,
                            w,
                            p,
                            "transferred_out",
                            qty,
                            transfer_id,
                            scenario=scenario,
                        )
                        if arrives:
                            incoming_transfers[(d + lag, destination, p)].append(
                                (arrived, transfer_id, scenario)
                            )

                    elif item.kind == "adjusted":
                        # An honest write-off: damaged items are thrown away and recorded.
                        qty = min(item.qty, true)
                        if qty == 0:
                            continue
                        true_stock[w][p] -= qty
                        book_stock[w][p] -= qty
                        record(day_start, item, w, p, "adjusted", -qty)

                    elif item.kind == "fraud_adjusted":
                        # S2: the employee takes the items and writes them off as damaged.
                        qty = min(item.qty, true)
                        if qty == 0:
                            continue
                        true_stock[w][p] -= qty
                        book_stock[w][p] -= qty
                        record(day_start, item, w, p, "adjusted", -qty)

                    elif item.kind == "theft":
                        # S1: items vanish from the shelf. Nothing is recorded.
                        qty = min(item.qty, true)
                        if qty == 0:
                            continue
                        true_stock[w][p] -= qty
                        when = day_start + timedelta(minutes=item.minute, seconds=item.second)
                        log.thefts.append((when, p, qty))

                # End of day: reorder from the supplier if the book stock is running low.
                position = book_stock[w][p] + on_order[w][p]
                if position <= reorder_point[p]:
                    qty = int(order_up_to[p] - position)
                    on_order[w][p] += qty
                    lag = int(rng.integers(2, 5))
                    if d + lag < horizon:
                        incoming_orders[(d + lag, w, p)].append(qty)

    events = pd.DataFrame(rows, columns=EVENT_COLUMNS[1:] + _INTERNAL_COLUMNS)

    # S5, the secret scenario (T30, T54): truck over-loading, planted on the finished events with
    # its own random numbers, so nothing above changes when it is switched on.
    hidden_plan = make_hidden_plan(cfg, world) if cfg.plant_hidden else None
    stolen = overload_shipments(cfg, world, hidden_plan, events) if hidden_plan else {}
    # S6 (T64): background outside theft, scaled by area crime. A simulated assumption, planted
    # last with its own random numbers, so S1 to S5 stay exactly as they were.
    background = (
        steal_in_background(cfg, world, events) if shrink and cfg.plant_background_theft else None
    )
    # A stable sort keeps same-second events in the order they were applied.
    events = events.sort_values("event_time", kind="stable").reset_index(drop=True)
    events.insert(0, "event_id", [f"EV{i:07d}" for i in range(1, len(events) + 1)])

    answer_key = None
    if shrink:
        row_to_event_id = dict(zip(events["_row"], events["event_id"], strict=True))
        answer_key = build_answer_key(cfg, world, shrink, log, events, row_to_event_id)
        if background is not None:
            answer_key["scenarios"].append(build_background_key(cfg, world, background))
    hidden_key = build_hidden_key(cfg, world, hidden_plan, events, stolen) if hidden_plan else None

    # History is everything before the first live business day (05:00 on day `cfg.days`).
    live_start = (
        datetime.combine(cfg.start_date, time()) + timedelta(days=cfg.days) + BUSINESS_DAY_STARTS_AT
    )
    events = events[EVENT_COLUMNS]
    is_live = events["event_time"] >= live_start
    history = events[~is_live].reset_index(drop=True)
    live = events[is_live].reset_index(drop=True)
    return history, live, stats, answer_key, hidden_key


def _pick(rng: np.random.Generator, options: list[str]) -> str:
    return options[int(rng.integers(len(options)))]


def _add(
    todo: list[_Planned],
    rng: np.random.Generator,
    kind: str,
    shift: str | None = None,
    minute: int | None = None,
    **extra,
) -> None:
    """Plan one event. With no minute given, pick a random time in the shift (or any shift)."""
    if minute is None:
        shift, minute = _random_minute(rng, shift)
    todo.append(
        _Planned(
            minute=minute,
            second=int(rng.integers(60)),
            seq=len(todo),
            kind=kind,
            shift=shift,
            **extra,
        )
    )


def _random_minute(rng: np.random.Generator, shift: str | None) -> tuple[str, int]:
    if shift is None:
        names = [name for name, _ in ANY_SHIFT_WEIGHTS]
        weights = [weight for _, weight in ANY_SHIFT_WEIGHTS]
        shift = names[int(rng.choice(len(names), p=weights))]
    start, end = SHIFT_WINDOWS[shift]
    return shift, int(rng.integers(start, end))


def _staff_by_warehouse_and_shift(world: World) -> list[dict[str, list[str]]]:
    staff = []
    for w in world.warehouses["warehouse_id"]:
        here = world.employees[world.employees["warehouse_id"] == w]
        staff.append(
            {
                shift: here.loc[here["shift"] == shift, "employee_id"].tolist()
                for shift in SHIFT_WINDOWS
            }
        )
    return staff
