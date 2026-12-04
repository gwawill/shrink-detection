"""Tests for S1, quiet insider theft on the night shift (T67: FR-48, FR-50, NFR-22, SC-31)."""

from dataclasses import replace

import pandas as pd
import pytest
from positions import event_times, positions_for

from shrink.generator import GeneratorConfig, generate
from shrink.generator.night_theft import MIN_LEFT, theft_window
from shrink.pipeline.answer_check import check_gaps, merge_hidden, planted_losses, visible_losses
from shrink.pipeline.detection import find_gap_findings
from shrink.pipeline.patterns import (
    EASY_TO_SELL,
    build_findings,
    false_alarms,
    hidden_found_as_unexplained,
    scenario_matches,
)

FULL = GeneratorConfig(plant_hidden=True)  # the dataset the pipeline really runs on
SMALL = GeneratorConfig(days=90, n_products=40, live_days=2, plant_hidden=True)
PATTERN_EVENT_TYPES = ["adjusted", "transferred_out", "transferred_in", "received", "counted"]


@pytest.fixture(scope="module")
def full():
    return generate(FULL)


@pytest.fixture(scope="module")
def s1(full):
    return full.answer_key["scenarios"][0]


def test_the_answer_key_names_a_night_shift_employee_at_w3(full, s1):
    assert (s1["scenario_id"], s1["type"], s1["warehouse_id"]) == ("S1", "night_theft", "W3")
    employee = full.world.employees.set_index("employee_id").loc[s1["employee_id"]]
    assert (employee["warehouse_id"], employee["shift"]) == ("W3", "night")
    assert s1["units_lost"] == sum(i["units"] for i in s1["incidents"])
    assert s1["product_ids"] == sorted({i["product_id"] for i in s1["incidents"]})


def test_a_believable_size(full, s1):
    """FR-48: one or two units on about one night in three, roughly 60 to 120 units in all."""
    assert 60 <= s1["units_lost"] <= 120
    assert {i["units"] for i in s1["incidents"]} <= {1, 2}
    window = theft_window(FULL)
    nights = window.end_day - window.start_day
    assert 0.2 <= len(s1["incidents"]) / nights <= 0.45


def test_it_happens_at_night_in_the_history_only(full, s1):
    first_live = full.live_events["event_time"].min()
    for incident in s1["incidents"]:
        when = pd.Timestamp(incident["time"])
        assert when.hour >= 22 or when.hour < 5
        assert s1["start_date"] <= when.date().isoformat() and when < first_live


def test_it_leans_towards_small_easy_to_sell_products(full, s1):
    """Shoes and accessories more than their share of the range; bulky equipment rarely."""
    category = full.world.products.set_index("product_id")["category"]
    stolen = pd.Series([category[i["product_id"]] for i in s1["incidents"]])
    assert stolen.isin(EASY_TO_SELL).mean() > category.isin(EASY_TO_SELL).mean() + 0.15
    assert (stolen == "equipment").mean() < 0.1


def test_the_insider_grows_bolder(s1):
    """Two-unit nights are more common in the second half of the window than in the first."""
    units = [i["units"] for i in s1["incidents"]]
    half = len(units) // 2
    assert sum(u == 2 for u in units[half:]) > sum(u == 2 for u in units[:half])


def test_s2_to_s6_do_not_change_and_only_w3_counts_go_down():
    """S1 is planted last with its own random numbers: switching it off changes nothing else."""
    with_s1, without = generate(SMALL), generate(replace(SMALL, plant_night_theft=False))
    assert with_s1.answer_key["scenarios"][1:] == without.answer_key["scenarios"]
    assert with_s1.hidden_key == without.hidden_key
    assert len(with_s1.events) == len(without.events)
    changed = with_s1.events["quantity"] != without.events["quantity"]
    assert changed.any()
    lowered = with_s1.events[changed]
    assert set(lowered["event_type"]) == {"counted"} and set(lowered["warehouse_id"]) == {"W3"}
    assert (lowered["quantity"] < without.events.loc[changed, "quantity"]).all()
    assert (lowered["quantity"] >= MIN_LEFT).all()  # never the last unit


def test_detection_on_the_full_dataset(full):
    """SC-31: the new pattern flags W3 and only W3, every scenario is found, S5 stays
    "unexplained", false alarms stay under 10%, and the gaps add up to the answer key."""
    key = merge_hidden(full.answer_key, full.hidden_key)
    position = positions_for(full)
    events = full.events[full.events["event_type"].isin(PATTERN_EVENT_TYPES)].merge(
        full.world.products[["product_id", "unit_price"]]
    )
    findings = build_findings(
        find_gap_findings(position), events, position, full.world.products, full.world.employees
    )
    losses = planted_losses(key, event_times(full))
    true_products = set(visible_losses(position, losses).index)

    small = findings[(findings["level"] == "warehouse")]
    assert list(small["pattern"]) == ["many_small_losses"]
    assert list(small["warehouse_id"]) == ["W3"]
    assert scenario_matches(findings, key) == {"S1": True, "S2": True, "S3": True, "S4": True}
    hit, found = hidden_found_as_unexplained(findings, key, true_products)
    assert found == hit > 0
    wrong = false_alarms(findings, key, true_products)
    assert len(wrong) / len(findings) < 0.10, wrong
    assert all(check_gaps(position, losses).values())
