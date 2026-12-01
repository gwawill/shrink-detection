"""S6, background outside theft: a simulated assumption (spec.md section 10; T64).

THE ASSUMPTION, stated plainly: higher area crime means more outside theft. Real data has not
shown this for these warehouses. We plant it on purpose, so the risk model experiment (T65) has
a real link between the area crime figure and loss to look for. A model that finds it proves
the pipeline from outside data to a prediction works; it does not prove crime causes shrink.

What happens: on some nights, people from outside slip into a warehouse and take one or two
units of an ordinary product. Nothing is recorded, so only the next stock count shows the gap.
How often it happens depends on the city's real FBI property-crime rate (from
`shrink.shared.area_crime`): at a city on the US average, each ordinary product has a
THEFT_CHANCE_PER_PRODUCT chance of being hit on a given night; at twice the US rate, twice that.
Setting it per product keeps the loss per product the same whatever the catalogue size. A city
without figures gets none, rather than a guessed rate.

How it is planted, and how it stays out of the way of S1 to S5 (SC-29):
- Like S5, it works on the finished events, after the main simulation, with its own random
  numbers (`default_rng([seed, 7])`). Every random choice before it stays the same, so the
  S1 to S5 answer keys are unchanged.
- It adds no events. It lowers every later count of a product by the units taken before it.
- It never takes the expensive products (the top 10% by price, which the "expensive products"
  pattern watches) or S5's products (so the secret scenario's evidence stays clean).
- It never takes the shelf's last unit, so the gaps add up exactly to the answer key.
- Its incidents are in the public answer key as S6, so the gap checks count them as planted.
"""

from datetime import datetime, time, timedelta

import numpy as np
import pandas as pd

from shrink.generator.config import GeneratorConfig
from shrink.generator.hidden import make_hidden_plan
from shrink.generator.world import World
from shrink.shared.area_crime import city_crime, load_area_crime

SCENARIO_ID = "S6"
THEFT_CHANCE_PER_PRODUCT = 0.002  # nightly chance per ordinary product, at the US crime rate
UNITS = (1, 3)  # 1 or 2 units each time (the upper bound is not included)
NIGHT = (1320, 1740)  # 22:00 to 05:00 the next morning, in minutes after midnight
EXPENSIVE_PRICE_QUANTILE = 0.9  # the same "expensive" line the detection pattern uses
MIN_LEFT = 1  # never take the shelf's last unit


def crime_ratios(world: World, crime: dict | None = None) -> dict[str, float]:
    """Warehouse id -> its city's property-crime rate divided by the US rate. Warehouses whose
    city has no saved figures are left out, so they get no background theft."""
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
    """The products background thieves take: not expensive, and not S5's."""
    prices = world.products["unit_price"]
    cutoff = prices.quantile(EXPENSIVE_PRICE_QUANTILE)
    hidden = {world.products["product_id"].iloc[p] for p in make_hidden_plan(cfg, world).products}
    return sorted(
        product
        for product, price in zip(world.products["product_id"], prices, strict=True)
        if price < cutoff and product not in hidden
    )


def steal_in_background(
    cfg: GeneratorConfig, world: World, events: pd.DataFrame, crime: dict | None = None
) -> list[dict]:
    """Plant the thefts in `events` (changed in place: later counts are lowered). Returns the
    incidents, in time order: {"time", "warehouse_id", "product_id", "units"}."""
    rng = np.random.default_rng([cfg.seed, 7])  # separate from every other random choice
    ratios = crime_ratios(world, crime)
    products = ordinary_products(cfg, world)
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

    incidents = []
    taken: dict[tuple[str, str], int] = {}
    for warehouse_id in world.warehouses["warehouse_id"]:
        ratio = ratios.get(warehouse_id)
        if ratio is None:
            continue
        # Nights of the history only, so the live days carry no planted loss.
        for day in range(cfg.days):
            for _ in range(int(rng.poisson(THEFT_CHANCE_PER_PRODUCT * ratio * len(products)))):
                product = products[int(rng.integers(len(products)))]
                minute, second = int(rng.integers(*NIGHT)), int(rng.integers(60))
                wanted = int(rng.integers(*UNITS))
                when = start + timedelta(days=day, minutes=minute, seconds=second)
                pair = (warehouse_id, product)
                # Thefts at one warehouse come in time order, so every earlier theft of this
                # product is also before every later count: each later count must keep at least
                # MIN_LEFT units after all of them plus this one.
                later = [qty for at, qty in shelf.get(pair, []) if at > when]
                if not later:
                    continue  # no count would ever see it
                units = min(wanted, min(later) - taken.get(pair, 0) - MIN_LEFT)
                if units <= 0:
                    continue
                taken[pair] = taken.get(pair, 0) + units
                incidents.append(
                    {
                        "time": when,
                        "warehouse_id": warehouse_id,
                        "product_id": product,
                        "units": units,
                    }
                )

    # The shelf now holds less than the books think: lower every later count.
    by_pair: dict[tuple[str, str], list[tuple[datetime, int]]] = {}
    for incident in incidents:
        key = (incident["warehouse_id"], incident["product_id"])
        by_pair.setdefault(key, []).append((incident["time"], incident["units"]))
    for index, row in counts.iterrows():
        thefts = by_pair.get((row["warehouse_id"], row["product_id"]))
        if thefts:
            gone = sum(units for at, units in thefts if at < row["event_time"])
            if gone:
                events.at[index, "quantity"] = int(row["quantity"]) - gone
    return sorted(incidents, key=lambda i: (i["time"], i["warehouse_id"], i["product_id"]))


def build_background_key(
    cfg: GeneratorConfig, world: World, incidents: list[dict], crime: dict | None = None
) -> dict:
    """The S6 entry for the public answer key. Unlike S1 to S5 it covers every warehouse, so
    each incident names its warehouse, and `warehouses` gives each one's crime ratio and loss."""
    ratios = crime_ratios(world, crime)
    price = dict(zip(world.products["product_id"], world.products["unit_price"], strict=True))
    city = dict(zip(world.warehouses["warehouse_id"], world.warehouses["city"], strict=True))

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
                "incidents": len(here),
                "units_lost": sum(i["units"] for i in here),
                "value_lost": value(here),
            }
        )
    last = cfg.start_date + timedelta(days=cfg.days - 1)
    return {
        "scenario_id": SCENARIO_ID,
        "type": "background_theft",
        "description": "Outside thieves take one or two units of an ordinary product on some "
        "nights, at every warehouse, with nothing recorded.",
        "assumption": "Simulated assumption: higher area crime means more outside theft. The "
        "nightly chance per product is the base chance times the city's FBI property-crime "
        "rate divided by the US rate. It is planted on purpose for the risk model experiment; "
        "it is not a finding about real warehouses.",
        "theft_chance_per_product_at_us_rate": THEFT_CHANCE_PER_PRODUCT,
        "start_date": cfg.start_date.isoformat(),
        "end_date": last.isoformat(),
        "warehouses": warehouses,
        "units_lost": sum(i["units"] for i in incidents),
        "value_lost": value(incidents),
        "incidents": [{**i, "time": i["time"].isoformat()} for i in incidents],
    }
