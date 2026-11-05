"""Build the fake world: warehouses, docks, shifts, employees and products.

These are the reference tables. They do not change during the simulation.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from faker import Faker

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


@dataclass(frozen=True)
class World:
    warehouses: pd.DataFrame
    docks: pd.DataFrame
    shifts: pd.DataFrame
    employees: pd.DataFrame
    products: pd.DataFrame


def build_world(cfg: GeneratorConfig, rng: np.random.Generator, fake: Faker) -> World:
    if cfg.n_warehouses > len(CITIES):
        raise ValueError(f"At most {len(CITIES)} warehouses are supported.")
    if cfg.n_warehouses < 2:
        raise ValueError("At least 2 warehouses are needed, so transfers have somewhere to go.")

    warehouse_ids = [f"W{i}" for i in range(1, cfg.n_warehouses + 1)]
    warehouses = pd.DataFrame(
        {
            "warehouse_id": warehouse_ids,
            "name": [f"{city} Distribution Center" for city in CITIES[: cfg.n_warehouses]],
            "city": list(CITIES[: cfg.n_warehouses]),
        }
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
        category, low, high = CATEGORIES[int(rng.integers(len(CATEGORIES)))]
        model = MODEL_WORDS[int(rng.integers(len(MODEL_WORDS)))]
        products.append(
            {
                "product_id": f"P{i:03d}",
                "name": f"{model} {category.title()} {int(rng.integers(1, 10))}",
                "category": category,
                "unit_price": round(float(rng.uniform(low, high)), 2),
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
