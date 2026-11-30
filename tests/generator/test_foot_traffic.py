"""Tests for the weekly foot traffic per warehouse (T56: FR-39, FR-40, NFR-20, SC-26, SC-27)."""

from dataclasses import replace

import pandas as pd
import pytest

from shrink.generator import GeneratorConfig, generate, write_dataset
from shrink.generator.foot_traffic import (
    FOOT_TRAFFIC_COLUMNS,
    _theft_nights_per_week,
    build_foot_traffic,
)

# The full-size default world: the night-theft trace is a weak trend, so it needs every week.
FULL = GeneratorConfig()


@pytest.fixture(scope="module")
def full():
    return generate(FULL)


def test_one_row_per_warehouse_per_full_week(full):
    """NFR-20: nothing smaller than one warehouse-week."""
    ft = full.foot_traffic
    assert list(ft.columns) == FOOT_TRAFFIC_COLUMNS
    weeks = FULL.days // 7
    assert len(ft) == len(full.world.warehouses) * weeks
    assert not ft.duplicated(["warehouse_id", "week_start"]).any()
    assert (ft["visits"] > 0).all()
    shares = ft[["day_share", "evening_share", "night_share"]].sum(axis=1)
    assert ((shares - 1).abs() < 0.001).all()


def test_the_day_shift_is_busiest_and_the_night_quietest(full):
    """Honest weeks follow the shift pattern: most people by day, a skeleton crew at night."""
    ft = full.foot_traffic
    assert (ft["day_share"] > ft["evening_share"]).mean() > 0.9
    assert (ft["evening_share"] > ft["night_share"]).mean() > 0.9


def test_it_is_repeatable_and_leaves_the_events_alone(full):
    """SC-26: built from the finished history with its own random numbers."""
    before = full.events.copy()
    again = build_foot_traffic(FULL, full.world, full.events, full.answer_key)
    pd.testing.assert_frame_equal(again, full.foot_traffic)
    pd.testing.assert_frame_equal(full.events, before)


def test_the_night_theft_trace_is_findable_but_weak(full):
    """FR-40 and SC-27: over the theft weeks the night share is higher on average, but most
    single theft weeks do not stand out from the honest week-to-week noise."""
    s1 = next(s for s in full.answer_key["scenarios"] if s["scenario_id"] == "S1")
    nights = _theft_nights_per_week(FULL, full.answer_key)
    rows = full.foot_traffic[full.foot_traffic["warehouse_id"] == s1["warehouse_id"]].copy()
    rows["theft_nights"] = [nights.get((s1["warehouse_id"], k), 0) for k in range(len(rows))]
    theft = rows[rows["theft_nights"] > 0]["night_share"]
    other = rows[rows["theft_nights"] == 0]["night_share"]
    assert len(theft) > 0 and len(other) > 0
    assert theft.mean() > other.mean()  # findable over many weeks
    standing_out = (theft - other.mean()) / other.std() > 2
    assert standing_out.mean() < 0.5  # but not obvious in a single week


def test_an_honest_world_has_no_trace():
    honest = replace(FULL, days=70, n_products=30, plant_shrink=False)
    dataset = generate(honest)
    assert _theft_nights_per_week(honest, dataset.answer_key) == {}
    assert len(dataset.foot_traffic) == len(dataset.world.warehouses) * 10


def test_it_is_written_with_the_other_tables(tmp_path):
    small = replace(FULL, days=21, n_products=20)
    paths = write_dataset(generate(small), tmp_path)
    saved = pd.read_parquet(paths["foot_traffic"])
    assert list(saved.columns) == FOOT_TRAFFIC_COLUMNS
    assert len(saved) == 5 * 3
