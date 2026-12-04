"""S6, break-ins: a simulated assumption (spec.md section 10, FR-46; T66).

THE ASSUMPTION, stated plainly: higher area crime means more break-ins. Real data has not shown
this for these warehouses. We plant it on purpose, so the site-level check (T65) has a real link
between the area crime figure and break-ins to look for. Finding it proves the pipeline from
outside data to a forecast works; it does not prove that crime causes shrink.

What happens: on a few rare nights, outsiders break into a warehouse and take several cartons of
one to three popular, ordinary products, about 20 to 60 units in all. This is how outside crime
really hits a fenced, alarmed distribution centre: rarely, and in bulk. (T64 first planted a
unit or two on many nights instead; a realism review replaced it, see spec.md section 10.)

How often: each warehouse's nightly chance is BASE_CHANCE_PER_NIGHT times its city's real FBI
property-crime rate divided by the US rate (from `shrink.shared.area_crime`). At the US rate
that is about one break-in in 180 nights; Memphis, at about 3.2 times the US rate, gets about
three times as many. A city without figures gets none, rather than a guessed rate.

What it leaves behind: the morning staff find signs of entry, so each break-in gets a short
security note (the answer key's `break_ins` list, turned into an incident note by
`shrink.rag.notes`). The note names the products that were hit but no unit counts, because
nobody knows the exact loss until the shelf is counted. The counts then show one large, sudden
gap on each product.

How it stays out of the way of S1 to S5 (SC-29):
- Like S5, it works on the finished events, after the main simulation, with its own random
  numbers (`default_rng([seed, 7])`). Every random choice before it stays the same, so the S2 to
  S5 answer keys are unchanged. S1 (T67) is planted after it: where a break-in nearly empties a
  shelf at W3, the insider has less left to take.
- It adds no events. It lowers every later count of a product by the units taken before it.
- It never takes the expensive products (the top 10% by price, which the "expensive products"
  pattern watches) or S5's products (so the secret scenario's evidence stays clean).
- It never takes the shelf's last unit, so the gaps add up exactly to the answer key.
- It only happens on history nights, so the live days carry no planted loss.
"""

from datetime import datetime, time, timedelta

import numpy as np
import pandas as pd

from shrink.generator.config import GeneratorConfig
from shrink.generator.hidden import make_hidden_plan
from shrink.generator.world import World
from shrink.shared.area_crime import city_crime, load_area_crime

SCENARIO_ID = "S6"
BASE_CHANCE_PER_NIGHT = 1 / 180  # at a city on the US crime rate: about one in 180 nights
CARTON_UNITS = 6  # units in one carton
CARTONS = (4, 11)  # 4 to 10 cartons a break-in, so about 24 to 60 units (upper bound excluded)
PRODUCTS_HIT = (1, 4)  # one to three products (upper bound excluded)
NIGHT = (1380, 1680)  # 23:00 to 04:00 the next morning, in minutes after midnight
POPULAR_SHARE = 0.3  # thieves go for what sells: the busiest 30% of a warehouse's products
EXPENSIVE_PRICE_QUANTILE = 0.9  # the same "expensive" line the detection pattern uses
MIN_LEFT = 1  # never take the shelf's last unit

# What the morning staff find. One is picked for each break-in.
SIGNS_OF_ENTRY = (
    "a forced side door and a cut padlock on the yard gate",
    "a roll-up dock door pried open from the outside",
    "a broken skylight above the storage racks",
    "a cut section of the perimeter fence and a forced emergency exit",
    "a smashed window in the returns area",
)


def crime_ratios(world: World, crime: dict | None = None) -> dict[str, float]:
    """Warehouse id -> its city's property-crime rate divided by the US rate. Warehouses whose
    city has no saved figures are left out, so they get no break-ins."""
    crime = load_area_crime() if crime is None else crime
    ratios = {}
    for warehouse_id, city in zip(
        world.warehouses["warehouse_id"], world.warehouses["city"], strict=True
    ):
        figures = city_crime(crime, city)
        if figures:
            ratios[warehouse_id] = float(figures["ratio_to_us"])
    return ratios


def ordinary_products(cfg: GeneratorConfig, world: World) -> list[str]:
    """The products break-in thieves may take: not expensive, and not S5's."""
    prices = world.products["unit_price"]
    cutoff = prices.quantile(EXPENSIVE_PRICE_QUANTILE)
    hidden = {world.products["product_id"].iloc[p] for p in make_hidden_plan(cfg, world).products}
    return sorted(
        product
        for product, price in zip(world.products["product_id"], prices, strict=True)
        if price < cutoff and product not in hidden
    )


def popular_products(events: pd.DataFrame, warehouse_id: str, ordinary: list[str]) -> list[str]:
    """The busiest POPULAR_SHARE of a warehouse's ordinary products, by units shipped. Ties are
    broken by product id, so the list is always the same for the same events."""
    shipped = events[(events["event_type"] == "shipped") & (events["warehouse_id"] == warehouse_id)]
    units = shipped.groupby("product_id")["quantity"].sum()
    ranked = sorted(ordinary, key=lambda p: (-int(units.get(p, 0)), p))
    return ranked[: max(1, round(len(ranked) * POPULAR_SHARE))]


def break_in_nights(cfg: GeneratorConfig, ratios: dict[str, float], rng) -> list[tuple[str, int]]:
    """(warehouse id, day) for every night with a break-in, warehouse by warehouse. Only history
    nights count, so the live days stay clean."""
    nights = []
    for warehouse_id, ratio in ratios.items():
        chance = min(1.0, BASE_CHANCE_PER_NIGHT * ratio)
        hits = rng.random(cfg.days) < chance
        nights += [(warehouse_id, int(day)) for day in np.flatnonzero(hits)]
    return nights


def plant_break_ins(
    cfg: GeneratorConfig, world: World, events: pd.DataFrame, crime: dict | None = None
) -> list[dict]:
    """Plant the break-ins in `events` (changed in place: later counts are lowered). Returns the
    break-ins in time order: {"break_in_id", "time", "warehouse_id", "signs_of_entry",
    "taken": [{"product_id", "units"}]}."""
    rng = np.random.default_rng([cfg.seed, 7])  # separate from every other random choice
    ratios = crime_ratios(world, crime)
    ordinary = ordinary_products(cfg, world)
    start = datetime.combine(cfg.start_date, time())

    counts = events[events["event_type"] == "counted"]
    # Every count of each product, as the events stand now: (time, units on the shelf).
    shelf: dict[tuple[str, str], list[tuple[datetime, int]]] = {}
    for when, warehouse_id, product, quantity in zip(
        counts["event_time"],
        counts["warehouse_id"],
        counts["product_id"],
        counts["quantity"],
        strict=True,
    ):
        shelf.setdefault((warehouse_id, product), []).append((when, int(quantity)))

    popular = {w: popular_products(events, w, ordinary) for w in ratios}
    break_ins = []
    taken: dict[tuple[str, str], int] = {}
    for warehouse_id, day in sorted(break_in_nights(cfg, ratios, rng), key=lambda n: n[1]):
        when = start + timedelta(
            days=day, minutes=int(rng.integers(*NIGHT)), seconds=int(rng.integers(60))
        )
        choices = popular[warehouse_id]
        n_products = min(int(rng.integers(*PRODUCTS_HIT)), len(choices))
        products = sorted(choices[i] for i in rng.choice(len(choices), n_products, replace=False))
        cartons = rng.multinomial(int(rng.integers(*CARTONS)), [1 / n_products] * n_products)
        sign = SIGNS_OF_ENTRY[int(rng.integers(len(SIGNS_OF_ENTRY)))]

        hit = []
        for product, n_cartons in zip(products, cartons, strict=True):
            pair = (warehouse_id, product)
            # Break-ins are taken in time order, so every earlier loss of this product is also
            # before every later count: each later count must keep MIN_LEFT units after all of
            # them plus this one.
            later = [qty for at, qty in shelf.get(pair, []) if at > when]
            if not later:
                continue  # no count would ever see it
            units = min(int(n_cartons) * CARTON_UNITS, min(later) - taken.get(pair, 0) - MIN_LEFT)
            if units <= 0:
                continue
            taken[pair] = taken.get(pair, 0) + units
            hit.append({"product_id": product, "units": units})
        if hit:
            break_ins.append(
                {
                    "break_in_id": f"BI{len(break_ins) + 1:03d}",
                    "time": when,
                    "warehouse_id": warehouse_id,
                    "signs_of_entry": sign,
                    "taken": hit,
                }
            )

    # The shelf now holds less than the books think: lower every later count.
    losses: dict[tuple[str, str], list[tuple[datetime, int]]] = {}
    for b in break_ins:
        for item in b["taken"]:
            key = (b["warehouse_id"], item["product_id"])
            losses.setdefault(key, []).append((b["time"], item["units"]))
    for index, row in counts.iterrows():
        lost = losses.get((row["warehouse_id"], row["product_id"]))
        if lost:
            gone = sum(units for at, units in lost if at < row["event_time"])
            if gone:
                events.at[index, "quantity"] = int(row["quantity"]) - gone
    return break_ins


def build_break_in_key(
    cfg: GeneratorConfig, world: World, break_ins: list[dict], crime: dict | None = None
) -> dict:
    """The S6 entry for the public answer key. Unlike S1 to S5 it covers every warehouse.

    `incidents` has one row per product hit, with its own warehouse, in the same shape the gap
    checks read for the other scenarios. `break_ins` has one row per break-in, with the signs of
    entry the security note describes. `warehouses` gives each one's crime ratio and loss."""
    ratios = crime_ratios(world, crime)
    price = dict(zip(world.products["product_id"], world.products["unit_price"], strict=True))
    city = dict(zip(world.warehouses["warehouse_id"], world.warehouses["city"], strict=True))
    incidents = [
        {
            "time": b["time"].isoformat(),
            "warehouse_id": b["warehouse_id"],
            "product_id": item["product_id"],
            "units": item["units"],
            "break_in_id": b["break_in_id"],
        }
        for b in break_ins
        for item in b["taken"]
    ]

    def value(rows) -> float:
        return round(sum(price[i["product_id"]] * i["units"] for i in rows), 2)

    warehouses = []
    for warehouse_id, ratio in ratios.items():
        here = [i for i in incidents if i["warehouse_id"] == warehouse_id]
        warehouses.append(
            {
                "warehouse_id": warehouse_id,
                "city": city[warehouse_id],
                "crime_ratio": ratio,
                "break_ins": sum(b["warehouse_id"] == warehouse_id for b in break_ins),
                "units_lost": sum(i["units"] for i in here),
                "value_lost": value(here),
            }
        )
    last = cfg.start_date + timedelta(days=cfg.days - 1)
    return {
        "scenario_id": SCENARIO_ID,
        "type": "break_ins",
        "description": "On rare nights, outsiders break in and take several cartons of one to "
        "three popular ordinary products. Staff find signs of entry the next morning; the exact "
        "loss shows only at the next counts.",
        "assumption": "Simulated assumption: higher area crime means more break-ins. The nightly "
        "chance is the base chance times the city's FBI property-crime rate divided by the US "
        "rate. It is planted on purpose for the site-level check; it is not a finding about "
        "real warehouses.",
        "break_in_chance_per_night_at_us_rate": round(BASE_CHANCE_PER_NIGHT, 6),
        "start_date": cfg.start_date.isoformat(),
        "end_date": last.isoformat(),
        "warehouses": warehouses,
        "units_lost": sum(i["units"] for i in incidents),
        "value_lost": value(incidents),
        "break_ins": [
            {
                "break_in_id": b["break_in_id"],
                "time": b["time"].isoformat(),
                "warehouse_id": b["warehouse_id"],
                "signs_of_entry": b["signs_of_entry"],
                "product_ids": [item["product_id"] for item in b["taken"]],
                "units": sum(item["units"] for item in b["taken"]),
            }
            for b in break_ins
        ],
        "incidents": incidents,
    }
