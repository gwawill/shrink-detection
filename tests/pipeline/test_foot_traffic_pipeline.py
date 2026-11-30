"""Tests for foot traffic in Silver, Gold and detection (T57: FR-41)."""

from datetime import date

import pandas as pd
import pytest
from positions import positions_for

from shrink.generator import GeneratorConfig, generate
from shrink.pipeline.detection import find_gap_findings
from shrink.pipeline.foot_traffic import (
    add_foot_traffic_evidence,
    clean_foot_traffic,
    night_share_evidence,
    weekly_view,
)
from shrink.pipeline.patterns import build_findings

PATTERN_EVENT_TYPES = ["adjusted", "transferred_out", "transferred_in", "received", "counted"]


@pytest.fixture(scope="module")
def full():
    """The full-size default world: the night-theft trend needs every week to show."""
    dataset = generate(GeneratorConfig())
    position = positions_for(dataset)
    clean, _ = clean_foot_traffic(dataset.foot_traffic)
    return dataset, position, weekly_view(clean, position)


def row(warehouse="W1", week="2025-01-01", visits=200, day=0.6, evening=0.3, night=0.1):
    return {
        "warehouse_id": warehouse,
        "week_start": week,
        "visits": visits,
        "day_share": day,
        "evening_share": evening,
        "night_share": night,
    }


def test_silver_drops_broken_rows_and_keeps_the_last_copy():
    raw = pd.DataFrame(
        [
            row(),
            row(visits=210),  # the same week uploaded again: the last copy wins
            row(week="2025-01-08", visits=-5),  # negative visits
            row(week="2025-01-15", night=0.5),  # shares add up to 1.4
            row(week="2025-01-22", night=-0.1, day=0.8),  # a share below zero
            row(warehouse=None, week="2025-01-29"),  # no warehouse
            row(week="not a date"),
        ]
    )
    clean, dropped = clean_foot_traffic(raw)
    assert dropped == 5
    assert len(clean) == 1
    assert clean.iloc[0]["visits"] == 210
    assert clean.iloc[0]["week_start"] == date(2025, 1, 1)


def test_the_generated_data_is_already_clean(full):
    dataset, _, _ = full
    clean, dropped = clean_foot_traffic(dataset.foot_traffic)
    assert dropped == 0 and len(clean) == len(dataset.foot_traffic)


def test_gold_has_one_row_per_warehouse_week_with_its_losses(full):
    dataset, position, weekly = full
    assert len(weekly) == len(dataset.foot_traffic)
    assert not weekly.duplicated(["warehouse_id", "week_start"]).any()
    assert weekly["visits"].sum() == dataset.foot_traffic["visits"].sum()
    # Losses add up to the positive gaps inside the foot-traffic weeks.
    last_day = max(weekly["week_start"]) + pd.Timedelta(days=6)
    gaps = position[(position["gap_units"].fillna(0) > 0) & (position["date"] <= last_day)]
    assert weekly["loss_units"].sum() == int(gaps["gap_units"].sum())


def test_the_night_theft_finding_cites_the_night_share(full):
    dataset, position, weekly = full
    events = dataset.events[dataset.events["event_type"].isin(PATTERN_EVENT_TYPES)].merge(
        dataset.world.products[["product_id", "unit_price"]]
    )
    findings = build_findings(
        find_gap_findings(position),
        events,
        position,
        dataset.world.products,
        dataset.world.employees,
    )
    with_evidence = add_foot_traffic_evidence(findings, weekly)
    # The one warehouse-level night-theft finding (its products are also labelled
    # "expensive_products", one row each, and stay as they are).
    pattern_level = (with_evidence["level"] == "warehouse") & (
        with_evidence["pattern"] == "expensive_products"
    )
    night_theft = with_evidence[pattern_level]
    assert len(night_theft) == 1
    assert "foot traffic: night visits were" in night_theft.iloc[0]["evidence"]
    # Every other finding is unchanged.
    pd.testing.assert_frame_equal(with_evidence[~pattern_level], findings[~pattern_level])


def test_no_evidence_when_the_foot_traffic_does_not_support_it():
    weeks = [f"2025-01-{d:02d}" for d in (1, 8, 15, 22, 29)] + ["2025-02-05"]
    weekly = pd.DataFrame([row(week=w, night=0.1) for w in weeks])
    weekly["week_start"] = pd.to_datetime(weekly["week_start"]).dt.date
    # The same night share inside and outside the loss period: nothing to cite.
    assert night_share_evidence(weekly, "W1", date(2025, 1, 22), date(2025, 2, 10)) is None
    # Too few weeks on one side: nothing to cite either.
    assert night_share_evidence(weekly, "W1", date(2025, 1, 1), date(2025, 2, 10)) is None
