"""Settings for the fake data generator.

Every random choice comes from `seed`, so the same settings always give the same data (NFR-4).
"""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class GeneratorConfig:
    seed: int = 42
    start_date: date = date(2025, 1, 1)
    days: int = 180

    # Extra days simulated after the history, kept apart as "live" events for the Kafka producer
    # (T13). They continue the same stock balances, so they can flow into the pipeline later.
    live_days: int = 7

    # Mix the four planted shrink scenarios (FR-2) into the honest events.
    plant_shrink: bool = True

    # Plant S1 as quiet insider theft (T67). Only planted together with the scenarios above;
    # switching it off leaves S2 to S6 exactly as they are (tests use this).
    plant_night_theft: bool = True

    # Also plant the secret fifth scenario, S5 return fraud (T30), for testing the discovery
    # agent. Its answer key goes to a separate file (hidden/answer_key_hidden.json).
    plant_hidden: bool = False

    # Also plant S6, rare break-ins, more often in cities with a higher real property-crime
    # rate (T66). A simulated assumption for the site-level check, written into the public
    # answer key. Only planted together with the four scenarios above.
    plant_break_ins: bool = True

    # Delivery problems for Silver to clean up (T07): the share of events sent twice, and how
    # many broken rows to add for each data-quality reason.
    duplicate_rate: float = 0.002
    broken_rows_per_reason: int = 5

    # Size of the fake world.
    n_warehouses: int = 5
    n_products: int = 200
    employees_per_warehouse: int = 8
    docks_per_warehouse: int = 3

    # Stock counts. A full count of every product happens every `full_count_every_days`
    # (and on day 0, as the opening balance). On other days each warehouse spot-counts a few
    # random products.
    full_count_every_days: int = 30
    spot_counts_per_warehouse: int = 4

    # Honest noise: the chance that a count is off by 1 to `max_miscount` units.
    miscount_rate: float = 0.02
    max_miscount: int = 2

    # Daily chance, per warehouse and product, of these less common events.
    shipment_rate: float = 0.3
    transfer_rate: float = 0.004
    damage_rate: float = 0.003
    # Chance that a sale comes back as a customer return a few days later.
    return_rate: float = 0.04
