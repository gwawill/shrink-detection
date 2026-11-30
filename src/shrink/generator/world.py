"""Build the fake world: warehouses, docks, shifts, employees and products.

These are the reference tables. They do not change during the simulation.
"""

import hashlib
from dataclasses import dataclass

import numpy as np
import pandas as pd
from faker import Faker

from shrink.brand import NEUTRAL, Brand
from shrink.generator.config import GeneratorConfig

# Shift name, start hour, end hour. The night shift runs past midnight and ends at 05:00,
# which leaves a quiet hour (05:00 to 06:00) for full stock counts.
SHIFTS = (("day", 6, 14), ("evening", 14, 22), ("night", 22, 5))

CITIES = (
    "Memphis",
    "Indianapolis",
    "Reno",
    "Allentown",
    "Dallas",
    "Atlanta",
    "Columbus",
    "Phoenix",
)

# Category name and its price range in dollars.
CATEGORIES = (
    ("running shoes", 80, 220),
    ("basketball shoes", 90, 250),
    ("lifestyle shoes", 60, 160),
    ("tops", 20, 70),
    ("bottoms", 30, 90),
    ("accessories", 10, 45),
    ("equipment", 15, 120),
)

MODEL_WORDS = (
    "Swift",
    "Apex",
    "Strider",
    "Pulse",
    "Vector",
    "Glide",
    "Summit",
    "Volt",
    "Drift",
    "Core",
)


# The last part of a style code: the colourway, as retail codes have (black, white, and so on).
COLOUR_CODES = ("001", "010", "100", "002", "400", "600", "700")


@dataclass(frozen=True)
class World:
    warehouses: pd.DataFrame
    docks: pd.DataFrame
    shifts: pd.DataFrame
    employees: pd.DataFrame
    products: pd.DataFrame


def style_code(product_number: int) -> str:
    """A retail-style product code such as "KD4071-010": two letters, four digits, then a
    three-digit colour code (T43). It comes from a fingerprint of the product number, not from
    the random generator, so adding it changes none of the random choices."""
    digest = hashlib.sha256(f"style-{product_number}".encode()).digest()
    letters = "".join(chr(ord("A") + digest[i] % 26) for i in (0, 1))
    digits = int.from_bytes(digest[2:4], "big") % 10_000
    colour = COLOUR_CODES[digest[4] % len(COLOUR_CODES)]
    return f"{letters}{digits:04d}-{colour}"


def _warehouse_labels(cfg: GeneratorConfig, brand: Brand) -> tuple[list[str], list[str]]:
    """Names and cities for W1, W2, ...: the brand's if it lists them, otherwise our own."""
    if brand.warehouses:
        if len(brand.warehouses) < cfg.n_warehouses:
            raise ValueError(
                f"The brand lists {len(brand.warehouses)} warehouses; "
                f"{cfg.n_warehouses} are needed."
            )
        chosen = brand.warehouses[: cfg.n_warehouses]
        return [w["name"] for w in chosen], [w["city"] for w in chosen]
    cities = list(CITIES[: cfg.n_warehouses])
    return [f"{city} Distribution Center" for city in cities], cities


def build_world(
    cfg: GeneratorConfig, rng: np.random.Generator, fake: Faker, brand: Brand = NEUTRAL
) -> World:
    """Build the reference tables. `brand` changes only names (T43): every random choice, and
    so every quantity, price and planted scenario, is the same for any brand."""
    if cfg.n_warehouses > len(CITIES):
        raise ValueError(f"At most {len(CITIES)} warehouses are supported.")
    if cfg.n_warehouses < 2:
        raise ValueError("At least 2 warehouses are needed, so transfers have somewhere to go.")
    unknown = set(brand.product_lines) - {category for category, _, _ in CATEGORIES}
    if unknown:
        known = ", ".join(category for category, _, _ in CATEGORIES)
        raise ValueError(f"The brand names unknown categories {sorted(unknown)}; use: {known}.")

    warehouse_ids = [f"W{i}" for i in range(1, cfg.n_warehouses + 1)]
    warehouse_names, warehouse_cities = _warehouse_labels(cfg, brand)
    warehouses = pd.DataFrame(
        {"warehouse_id": warehouse_ids, "name": warehouse_names, "city": warehouse_cities}
    )

    docks = pd.DataFrame(
        [
            {"dock_id": f"{w}-D{d}", "warehouse_id": w}
            for w in warehouse_ids
            for d in range(1, cfg.docks_per_warehouse + 1)
        ]
    )

    shifts = pd.DataFrame(SHIFTS, columns=["shift", "start_hour", "end_hour"])

    # Spread each warehouse's staff across the three shifts in turn: day, evening, night, day...
    shift_names = [name for name, _, _ in SHIFTS]
    employees = []
    for w in warehouse_ids:
        for i in range(cfg.employees_per_warehouse):
            employees.append(
                {
                    "employee_id": f"EMP{len(employees) + 1:03d}",
                    "name": fake.name(),
                    "warehouse_id": w,
                    "shift": shift_names[i % len(shift_names)],
                }
            )
    employees = pd.DataFrame(employees)

    products = []
    for i in range(1, cfg.n_products + 1):
        # The same four draws, in the same order, whatever the brand. Only the words differ.
        category, low, high = CATEGORIES[int(rng.integers(len(CATEGORIES)))]
        pick = int(rng.integers(len(MODEL_WORDS)))
        number = int(rng.integers(1, 10))
        price = round(float(rng.uniform(low, high)), 2)
        lines = brand.product_lines.get(category)
        if lines:
            name = f"{brand.name} {lines[pick % len(lines)]} {number}"
        else:
            name = f"{MODEL_WORDS[pick]} {category.title()} {number}"
        products.append(
            {
                "product_id": f"P{i:03d}",
                "name": name,
                "category": category,
                "unit_price": price,
                "style_code": style_code(i),
            }
        )
    products = pd.DataFrame(products)

    return World(
        warehouses=warehouses,
        docks=docks,
        shifts=shifts,
        employees=employees,
        products=products,
    )
