"""Tests for the live days simulated after the history (T13)."""

from dataclasses import replace
from datetime import timedelta

import pandas as pd
import pytest
from replay import count_gaps

from shrink.generator import GeneratorConfig, generate
from shrink.shared.position import business_day

HONEST = GeneratorConfig(
    seed=4, days=40, live_days=5, n_products=15, plant_shrink=False, miscount_rate=0.0
)


@pytest.fixture(scope="module")
def dataset():
    return generate(HONEST)


def test_live_events_cover_the_days_after_the_history(dataset):
    history_days = {business_day(t) for t in dataset.events["event_time"]}
    live_days = {business_day(t) for t in dataset.live_events["event_time"]}
    last_history = HONEST.start_date + timedelta(days=HONEST.days - 1)
    assert max(history_days) == last_history
    assert min(live_days) == last_history + timedelta(days=1)
    assert len(live_days) == HONEST.live_days


def test_live_event_ids_continue_after_the_history(dataset):
    assert dataset.live_events["event_id"].min() > dataset.events["event_id"].max()
    combined = pd.concat([dataset.events, dataset.live_events])
    assert combined["event_id"].is_unique


def test_live_events_continue_the_same_stock_balances(dataset):
    """With no noise and no shrink, history followed by live events never shows a gap."""
    combined = pd.concat([dataset.events, dataset.live_events], ignore_index=True)
    gaps = count_gaps(combined)
    assert len(gaps) > len(count_gaps(dataset.events))  # the live days include counts too
    assert set(gaps) == {0}


def test_no_live_days_means_no_live_events():
    dataset = generate(replace(HONEST, live_days=0))
    assert dataset.live_events.empty


def test_live_events_are_written_outside_the_upload_folder(dataset, tmp_path):
    from shrink.generator import write_dataset

    paths = write_dataset(dataset, tmp_path)
    assert paths["live_events"] == tmp_path / "live" / "live_events.parquet"
    assert len(pd.read_parquet(paths["live_events"])) == len(dataset.live_events)


def test_every_live_event_passes_the_silver_checks(dataset):
    """Silver merges live events into the history (T20) and expects none to be quarantined."""
    from shrink.pipeline.quality import find_problem

    product_ids = set(dataset.world.products["product_id"])
    warehouse_ids = set(dataset.world.warehouses["warehouse_id"])
    problems = [
        find_problem(row, product_ids, warehouse_ids)
        for row in dataset.live_events.to_dict("records")
    ]
    assert problems and set(problems) == {None}
