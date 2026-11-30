"""Tests for the weekly site activity per warehouse (T56, T58: FR-39, NFR-20, SC-26)."""

from dataclasses import replace

import pandas as pd
import pytest

from shrink.generator import GeneratorConfig, generate, write_dataset
from shrink.generator.foot_traffic import (
    FOOT_TRAFFIC_COLUMNS,
    _unrecorded_movement,
    build_foot_traffic,
)

# Small but with every scenario, including the secret one, so both kinds of unrecorded
# movement are present.
SMALL = GeneratorConfig(days=70, n_products=40, live_days=2, plant_hidden=True)


@pytest.fixture(scope="module")
def dataset():
    return generate(SMALL)


def test_one_row_per_warehouse_per_full_week(dataset):
    ft = dataset.foot_traffic
    assert list(ft.columns) == FOOT_TRAFFIC_COLUMNS  # visits only: no night shares any more
    assert len(ft) == len(dataset.world.warehouses) * (SMALL.days // 7)
    assert not ft.duplicated(["warehouse_id", "week_start"]).any()


def test_every_week_is_far_above_the_privacy_threshold(dataset):
    """NFR-20: real location data shows nothing below 50 phones; a large distribution centre
    has hundreds of people a day, so every week is far above it."""
    assert (dataset.foot_traffic["visits"] >= 1000).all()


def test_it_is_repeatable_and_leaves_the_events_alone(dataset):
    """SC-26: built from the finished history with its own random numbers."""
    before = dataset.events.copy()
    again = build_foot_traffic(
        SMALL, dataset.world, dataset.events, dataset.answer_key, dataset.hidden_key
    )
    pd.testing.assert_frame_equal(again, dataset.foot_traffic)
    pd.testing.assert_frame_equal(dataset.events, before)


def test_visits_follow_the_stock_that_really_moved(dataset):
    """S4's over-recorded receipts never physically arrived, and S5's over-loaded trucks
    carried units the books never saw. Real movement corrects the books for both."""
    times = dict(zip(dataset.events["event_id"], dataset.events["event_time"], strict=True))
    movement = list(_unrecorded_movement(SMALL, dataset.answer_key, dataset.hidden_key, times))
    s4 = next(s for s in dataset.answer_key["scenarios"] if s["scenario_id"] == "S4")
    s5 = dataset.hidden_key["scenarios"][0]
    fewer = sum(units for (warehouse, _), units in movement if units < 0)
    more = sum(units for (warehouse, _), units in movement if units > 0)
    assert fewer == -s4["units_lost"] < 0
    assert more == s5["units_lost"] > 0
    assert {w for (w, _), u in movement if u < 0} == {s4["warehouse_id"]}
    assert {w for (w, _), u in movement if u > 0} == {s5["warehouse_id"]}


def test_an_honest_world_has_nothing_unrecorded():
    honest = replace(SMALL, plant_shrink=False, plant_hidden=False)
    dataset = generate(honest)
    times = dict(zip(dataset.events["event_id"], dataset.events["event_time"], strict=True))
    assert list(_unrecorded_movement(honest, dataset.answer_key, None, times)) == []
    assert len(dataset.foot_traffic) == len(dataset.world.warehouses) * 10


def test_it_is_written_with_the_other_tables(tmp_path):
    small = replace(SMALL, days=21, n_products=20, plant_hidden=False)
    paths = write_dataset(generate(small), tmp_path)
    saved = pd.read_parquet(paths["foot_traffic"])
    assert list(saved.columns) == FOOT_TRAFFIC_COLUMNS
    assert len(saved) == 5 * 3
