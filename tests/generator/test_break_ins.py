"""Tests for S6, break-ins scaled by area crime (T66: FR-46, NFR-21, SC-29, SC-30)."""

import re
from collections import Counter
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from shrink.generator import GeneratorConfig, generate
from shrink.generator.break_ins import (
    BASE_CHANCE_PER_NIGHT,
    CARTON_UNITS,
    CARTONS,
    MIN_LEFT,
    break_in_nights,
    ordinary_products,
    plant_break_ins,
    popular_products,
)
from shrink.generator.hidden import make_hidden_plan
from shrink.rag.notes import make_briefs

# A long history, so the real crime figures give a handful of break-ins to test.
LONG = GeneratorConfig(days=360, n_products=40, live_days=2, plant_hidden=True)


@pytest.fixture(scope="module")
def without():
    return generate(replace(LONG, plant_break_ins=False))


@pytest.fixture(scope="module")
def with_s6():
    return generate(LONG)


# S6 on its own: S1 (T67) is planted after S6 and lowers counts too, so tests that compare
# counts switch it off to see exactly what the break-ins did.
@pytest.fixture(scope="module")
def alone_without():
    return generate(replace(LONG, plant_break_ins=False, plant_night_theft=False))


@pytest.fixture(scope="module")
def alone_with():
    return generate(replace(LONG, plant_night_theft=False))


@pytest.fixture(scope="module")
def s6(with_s6):
    return next(s for s in with_s6.answer_key["scenarios"] if s["scenario_id"] == "S6")


def test_s1_to_s5_do_not_change(without, with_s6):
    """SC-29: S6 has its own random numbers, so S2 to S5 stay exactly the same. S1 (T67) is
    planted after S6, so a break-in that nearly empties a shelf at W3 can leave the insider less
    to take: S1 can only lose thefts or units, never gain or move them."""

    def by_id(dataset):
        return {s["scenario_id"]: s for s in dataset.answer_key["scenarios"]}

    now, before = by_id(with_s6), by_id(without)
    assert [now[i] for i in ("S2", "S3", "S4")] == [before[i] for i in ("S2", "S3", "S4")]
    assert with_s6.hidden_key == without.hidden_key
    taken_before = {(i["time"], i["product_id"]): i["units"] for i in before["S1"]["incidents"]}
    for incident in now["S1"]["incidents"]:
        assert incident["units"] <= taken_before[(incident["time"], incident["product_id"])]


def test_no_events_are_added_and_only_counts_go_down(alone_without, alone_with):
    without, with_s6 = alone_without, alone_with
    assert len(with_s6.events) == len(without.events)
    for column in ("event_id", "event_time", "event_type", "warehouse_id", "employee_id"):
        assert with_s6.events[column].equals(without.events[column])
    changed = with_s6.events["quantity"] != without.events["quantity"]
    assert changed.any()
    assert set(with_s6.events.loc[changed, "event_type"]) == {"counted"}
    assert (with_s6.events.loc[changed, "quantity"] < without.events.loc[changed, "quantity"]).all()
    assert (with_s6.events.loc[changed, "quantity"] >= MIN_LEFT).all()  # never the last unit


def test_the_answer_key_states_the_assumption_and_adds_up(s6):
    assert s6["type"] == "break_ins"
    assert s6["assumption"].startswith("Simulated assumption")
    assert len(s6["break_ins"]) > 0
    assert s6["units_lost"] == sum(i["units"] for i in s6["incidents"]) > 0
    assert s6["units_lost"] == sum(b["units"] for b in s6["break_ins"])
    assert sum(w["units_lost"] for w in s6["warehouses"]) == s6["units_lost"]
    assert sum(w["break_ins"] for w in s6["warehouses"]) == len(s6["break_ins"])


def test_each_break_in_is_large_and_hits_one_to_three_products(s6):
    """SC-30: several cartons at once, not a unit here and there. The shelf can hold less than
    the cartons drawn, so the lower bound is loose; most reach the full 4 cartons."""
    for b in s6["break_ins"]:
        assert 1 <= len(b["product_ids"]) <= 3
        assert b["units"] <= (CARTONS[1] - 1) * CARTON_UNITS
    sizes = [b["units"] for b in s6["break_ins"]]
    assert np.median(sizes) >= CARTONS[0] * CARTON_UNITS


def test_each_break_in_shows_as_one_large_gap(alone_with, alone_without, s6):
    """SC-30: at the first count after a break-in, the shelf is short by the units taken. After a
    break-in on one of the last nights, that first count can fall in the live days."""
    with_s6, without = alone_with, alone_without
    # S1 comes after S6, so the break-ins are the same with or without it.
    assert next(s for s in with_s6.answer_key["scenarios"] if s["scenario_id"] == "S6") == s6

    def all_counts(dataset):
        events = pd.concat([dataset.events, dataset.live_events], ignore_index=True)
        return events[events["event_type"] == "counted"]

    counts_with, counts_without = all_counts(with_s6), all_counts(without)
    drop = counts_without["quantity"] - counts_with["quantity"]
    for b in s6["break_ins"]:
        when = pd.Timestamp(b["time"])
        for product in b["product_ids"]:
            here = counts_with[
                (counts_with["warehouse_id"] == b["warehouse_id"])
                & (counts_with["product_id"] == product)
                & (counts_with["event_time"] > when)
            ]
            first = here["event_time"].idxmin()
            # Every break-in of this product before that count: a second one can come before it.
            earlier = [
                i["units"]
                for i in s6["incidents"]
                if (i["warehouse_id"], i["product_id"]) == (b["warehouse_id"], product)
                and pd.Timestamp(i["time"]) < here.loc[first, "event_time"]
            ]
            assert drop[first] == sum(earlier)


def test_every_break_in_has_a_security_note_for_the_same_night(with_s6, s6):
    """SC-30: one note per break-in, naming the warehouse and the signs of entry, but no unit
    counts: only the next stock count shows how much was taken."""
    briefs = make_briefs(
        with_s6.answer_key, with_s6.world.products, with_s6.world.warehouses, seed=42
    )
    notes = [b for b in briefs if b.scenario_id == "S6"]
    assert len(notes) == len(s6["break_ins"])
    for note, b in zip(notes, s6["break_ins"], strict=True):
        night = (pd.Timestamp(b["time"]) - pd.Timedelta(hours=12)).date().isoformat()
        assert note.date == night and note.warehouse_id == b["warehouse_id"]
        assert b["signs_of_entry"] in note.facts
        assert not re.search(r"\d+ (units|cartons)", note.facts)  # no counts in the note


def test_existing_notes_keep_their_ids(with_s6, without):
    """The break-in notes come last, so every other note keeps its id. S1's notes can describe
    different nights (a break-in can leave the insider less to take), but keep their ids."""

    def others(dataset):
        briefs = make_briefs(
            dataset.answer_key, dataset.world.products, dataset.world.warehouses, seed=42
        )
        return [b for b in briefs if b.scenario_id != "S6"]

    now, before = others(with_s6), others(without)
    assert [(b.note_id, b.scenario_id) for b in now] == [(b.note_id, b.scenario_id) for b in before]
    assert [b for b in now if b.scenario_id != "S1"] == [b for b in before if b.scenario_id != "S1"]


def test_more_crime_means_more_break_ins():
    """FR-46: the nightly chance is the base chance times the crime ratio. Over many nights a
    city at three times the US rate has about three times the break-ins."""
    cfg = GeneratorConfig(days=36_000)
    nights = break_in_nights(cfg, {"W1": 3.0, "W2": 1.0}, np.random.default_rng(1))
    per_warehouse = Counter(warehouse for warehouse, _ in nights)
    assert per_warehouse["W2"] == pytest.approx(36_000 * BASE_CHANCE_PER_NIGHT, rel=0.15)
    assert per_warehouse["W1"] / per_warehouse["W2"] == pytest.approx(3.0, rel=0.15)


def test_a_city_without_figures_gets_none(without):
    crime = {"cities": {"Memphis": {"ratio_to_us": 3.0}}}  # only W1's city
    events = without.events.copy()
    break_ins = plant_break_ins(LONG, without.world, events, crime)
    assert {b["warehouse_id"] for b in break_ins} <= {"W1"}


def test_only_popular_ordinary_products_are_taken(with_s6, s6):
    products = with_s6.world.products.set_index("product_id")["unit_price"]
    taken = {i["product_id"] for i in s6["incidents"]}
    assert products[sorted(taken)].max() < products.quantile(0.9)  # never the expensive band
    hidden = {products.index[p] for p in make_hidden_plan(LONG, with_s6.world).products}
    assert not taken & hidden  # never S5's products
    ordinary = ordinary_products(LONG, with_s6.world)
    # The break-ins were planted before the history and live days were split.
    events = pd.concat([with_s6.events, with_s6.live_events], ignore_index=True)
    for i in s6["incidents"]:
        assert i["product_id"] in popular_products(events, i["warehouse_id"], ordinary)


def test_break_ins_happen_at_night_and_never_in_the_live_days(with_s6, s6):
    for b in s6["break_ins"]:
        hour = pd.Timestamp(b["time"]).hour
        assert hour >= 23 or hour < 4
    last = max(pd.Timestamp(b["time"]) for b in s6["break_ins"])
    assert last < with_s6.live_events["event_time"].min()


def test_switched_off_without_the_other_scenarios():
    honest = generate(replace(LONG, days=60, plant_shrink=False, plant_hidden=False))
    assert honest.answer_key is None
