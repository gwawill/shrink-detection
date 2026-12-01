"""Tests for S6, background outside theft scaled by area crime (T64: FR-44, NFR-21, SC-29)."""

from dataclasses import replace

import pandas as pd
import pytest

from shrink.generator import GeneratorConfig, generate
from shrink.generator.background import ordinary_products, steal_in_background
from shrink.generator.hidden import make_hidden_plan

SMALL = GeneratorConfig(days=90, n_products=40, live_days=2, plant_hidden=True)


@pytest.fixture(scope="module")
def without():
    return generate(replace(SMALL, plant_background_theft=False))


@pytest.fixture(scope="module")
def with_s6():
    return generate(SMALL)


@pytest.fixture(scope="module")
def s6(with_s6):
    return next(s for s in with_s6.answer_key["scenarios"] if s["scenario_id"] == "S6")


def test_s1_to_s5_do_not_change(without, with_s6):
    """SC-29: S6 is planted last with its own random numbers."""
    old = [s for s in with_s6.answer_key["scenarios"] if s["scenario_id"] != "S6"]
    assert old == without.answer_key["scenarios"]
    assert with_s6.hidden_key == without.hidden_key


def test_no_events_are_added_and_only_counts_go_down(without, with_s6):
    assert len(with_s6.events) == len(without.events)
    for column in ("event_id", "event_time", "event_type", "warehouse_id", "employee_id"):
        assert with_s6.events[column].equals(without.events[column])
    changed = with_s6.events["quantity"] != without.events["quantity"]
    assert changed.any()
    assert set(with_s6.events.loc[changed, "event_type"]) == {"counted"}
    assert (with_s6.events.loc[changed, "quantity"] < without.events.loc[changed, "quantity"]).all()
    assert (with_s6.events.loc[changed, "quantity"] >= 1).all()  # never the shelf's last unit


def test_the_answer_key_states_the_assumption(s6):
    assert s6["type"] == "background_theft"
    assert s6["assumption"].startswith("Simulated assumption")
    assert s6["units_lost"] == sum(i["units"] for i in s6["incidents"]) > 0
    assert sum(w["units_lost"] for w in s6["warehouses"]) == s6["units_lost"]


def test_more_crime_means_more_theft(s6):
    """Memphis is at about 3.2 times the US rate, Allentown just under it."""
    by_city = {w["city"]: w for w in s6["warehouses"]}
    assert by_city["Memphis"]["crime_ratio"] > by_city["Allentown"]["crime_ratio"]
    assert by_city["Memphis"]["incidents"] > 2 * by_city["Allentown"]["incidents"]


def test_the_rate_follows_the_ratio_and_a_city_without_figures_gets_none(without):
    """Same events, same random numbers: only the crime figures differ."""
    crime = {
        "cities": {
            "Memphis": {"ratio_to_us": 4.0},  # W1
            "Indianapolis": {"ratio_to_us": 1.0},  # W2
        }
    }
    events = without.events.copy()
    incidents = steal_in_background(SMALL, without.world, events, crime)
    per_warehouse = pd.Series([i["warehouse_id"] for i in incidents]).value_counts()
    assert set(per_warehouse.index) == {"W1", "W2"}  # W3 to W5 have no figures here
    assert per_warehouse["W1"] > 2 * per_warehouse["W2"]


def test_only_ordinary_products_are_taken(with_s6, s6):
    products = with_s6.world.products.set_index("product_id")["unit_price"]
    taken = {i["product_id"] for i in s6["incidents"]}
    assert products[sorted(taken)].max() < products.quantile(0.9)  # never the expensive band
    hidden = {products.index[p] for p in make_hidden_plan(SMALL, with_s6.world).products}
    assert not taken & hidden  # never S5's products
    assert taken <= set(ordinary_products(SMALL, with_s6.world))


def test_live_days_carry_no_new_loss(with_s6, s6):
    last = max(pd.Timestamp(i["time"]) for i in s6["incidents"])
    assert last < with_s6.live_events["event_time"].min()


def test_switched_off_without_the_other_scenarios():
    honest = generate(replace(SMALL, plant_shrink=False, plant_hidden=False))
    assert honest.answer_key is None
