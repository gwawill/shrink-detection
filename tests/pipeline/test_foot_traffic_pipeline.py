"""Tests for site activity in Silver and Gold (T57, T58: FR-39, NFR-20)."""

from datetime import date

import pandas as pd
import pytest
from positions import positions_for

from shrink.generator import GeneratorConfig, generate
from shrink.pipeline.foot_traffic import MIN_VISITS, clean_foot_traffic, weekly_view

SMALL = GeneratorConfig(days=70, n_products=40)


@pytest.fixture(scope="module")
def small():
    dataset = generate(SMALL)
    position = positions_for(dataset)
    clean, _ = clean_foot_traffic(dataset.foot_traffic)
    return dataset, position, weekly_view(clean, position)


def row(warehouse="W1", week="2025-01-01", visits=2000, **extra):
    return {"warehouse_id": warehouse, "week_start": week, "visits": visits, **extra}


def test_silver_drops_broken_rows_and_keeps_the_last_copy():
    raw = pd.DataFrame(
        [
            row(),
            row(visits=2100),  # the same week uploaded again: the last copy wins
            row(week="2025-01-08", visits=MIN_VISITS - 1),  # below the privacy threshold
            row(week="2025-01-15", visits=-5),
            row(warehouse=None, week="2025-01-22"),  # no warehouse
            row(week="not a date"),
        ]
    )
    clean, dropped = clean_foot_traffic(raw)
    assert dropped == 4
    assert len(clean) == 1
    assert clean.iloc[0]["visits"] == 2100
    assert clean.iloc[0]["week_start"] == date(2025, 1, 1)


def test_columns_from_the_old_night_share_version_are_ignored():
    """Bronze still holds files from before T58, with day/evening/night shares."""
    raw = pd.DataFrame([row(day_share=0.6, evening_share=0.3, night_share=0.1)])
    clean, dropped = clean_foot_traffic(raw)
    assert dropped == 0
    assert list(clean.columns) == ["warehouse_id", "week_start", "visits"]


def test_the_generated_data_is_already_clean(small):
    dataset, _, _ = small
    clean, dropped = clean_foot_traffic(dataset.foot_traffic)
    assert dropped == 0 and len(clean) == len(dataset.foot_traffic)


def test_gold_has_one_row_per_warehouse_week_with_its_losses(small):
    dataset, position, weekly = small
    assert len(weekly) == len(dataset.foot_traffic)
    assert not weekly.duplicated(["warehouse_id", "week_start"]).any()
    assert weekly["visits"].sum() == dataset.foot_traffic["visits"].sum()
    # Losses add up to the positive gaps inside the weeks covered.
    last_day = max(weekly["week_start"]) + pd.Timedelta(days=6)
    gaps = position[(position["gap_units"].fillna(0) > 0) & (position["date"] <= last_day)]
    assert weekly["loss_units"].sum() == int(gaps["gap_units"].sum())
