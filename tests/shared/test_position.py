"""Tests for the expected-stock rule and the Gold answer check (T08: FR-6, FR-7)."""

from dataclasses import replace

import pandas as pd
import pytest
from replay import gaps_by_pair

from shrink.generator import GeneratorConfig, generate
from shrink.pipeline.answer_check import NOISE_TOLERANCE, check_gaps, planted_losses
from shrink.shared.position import POSITION_COLUMNS, business_day, daily_position


def make_events(rows):
    """Small hand-made events for one warehouse and product, priced at $10."""
    events = pd.DataFrame(rows, columns=["event_time", "event_type", "quantity"])
    events["event_time"] = pd.to_datetime(events["event_time"])
    events["event_id"] = [f"EV{i:07d}" for i in range(1, len(events) + 1)]
    events["warehouse_id"] = "W1"
    events["product_id"] = "P001"
    events["unit_price"] = 10.0
    return events


def test_hand_made_example():
    events = make_events(
        [
            ("2025-01-01 05:00", "counted", 100),  # opening balance: not a gap
            ("2025-01-01 09:00", "sold", 7),
            ("2025-01-01 10:00", "received", 20),
            ("2025-01-02 11:00", "adjusted", -3),
            # 2025-01-03: no events at all
            ("2025-01-04 08:00", "shipped", 10),
            ("2025-01-04 12:00", "counted", 95),  # books say 100, shelf has 95: 5 missing
            ("2025-01-04 15:00", "returned", 2),
        ]
    )
    position = daily_position(events).set_index("date")
    day = pd.Timestamp

    assert list(daily_position(events).columns) == POSITION_COLUMNS
    assert len(position) == 4  # Jan 1 to Jan 4, including the empty day

    jan1 = position.loc[day("2025-01-01").date()]
    assert (jan1["sold"], jan1["received"], jan1["counted"]) == (7, 20, 100)
    assert pd.isna(jan1["gap_units"])  # the opening count is not a gap
    assert jan1["expected_end_of_day"] == 113

    jan2 = position.loc[day("2025-01-02").date()]
    assert jan2["adjusted"] == -3 and jan2["expected_end_of_day"] == 110

    jan3 = position.loc[day("2025-01-03").date()]
    assert jan3["counts"] == 0 and jan3["expected_end_of_day"] == 110  # carried forward

    jan4 = position.loc[day("2025-01-04").date()]
    assert jan4["expected_before_count"] == 100
    assert jan4["counted"] == 95
    assert jan4["gap_units"] == 5
    assert jan4["gap_value"] == 50.0
    assert jan4["expected_end_of_day"] == 97  # reset to 95, then 2 returned


def test_two_counts_in_one_day_add_their_gaps():
    events = make_events(
        [
            ("2025-01-01 05:00", "counted", 50),
            ("2025-01-02 06:00", "counted", 48),  # gap 2
            ("2025-01-02 07:00", "sold", 3),
            ("2025-01-02 20:00", "counted", 44),  # books 45, gap 1
        ]
    )
    jan2 = daily_position(events).iloc[1]
    assert jan2["counts"] == 2
    assert jan2["expected_before_count"] == 50
    assert jan2["gap_units"] == 3
    assert jan2["counted"] == 44


# ---- Whole generated datasets ------------------------------------------------------------

SHRINK = GeneratorConfig(seed=11, days=90, n_products=20, spot_counts_per_warehouse=4)


def positions_for(dataset) -> pd.DataFrame:
    events = dataset.events.merge(dataset.world.products[["product_id", "unit_price"]])
    through = business_day(events["event_time"].max())
    parts = [
        daily_position(group, through)
        for _, group in events.groupby(["warehouse_id", "product_id"])
    ]
    return pd.concat(parts, ignore_index=True)


def test_night_shift_after_midnight_belongs_to_the_day_it_started():
    events = make_events(
        [
            ("2025-01-01 05:00", "counted", 10),
            ("2025-01-01 23:00", "sold", 1),
            ("2025-01-02 03:00", "sold", 1),  # still the Jan 1 night shift
            ("2025-01-02 05:30", "counted", 8),  # first thing on Jan 2
        ]
    )
    position = daily_position(events).set_index("date")
    jan1 = position.loc[pd.Timestamp("2025-01-01").date()]
    assert jan1["sold"] == 2


def test_rows_continue_through_the_given_day():
    events = make_events([("2025-01-01 05:00", "counted", 10)])
    position = daily_position(events, through=pd.Timestamp("2025-01-05").date())
    assert len(position) == 5
    assert (position["expected_end_of_day"] == 10).all()


@pytest.fixture(scope="module")
def dataset():
    return generate(SHRINK)


@pytest.fixture(scope="module")
def position(dataset):
    return positions_for(dataset)


def test_one_row_per_warehouse_product_and_day(position):
    pairs = SHRINK.n_warehouses * SHRINK.n_products
    assert len(position) == pairs * SHRINK.days
    assert not position.duplicated(["warehouse_id", "product_id", "date"]).any()


def test_gaps_agree_with_the_independent_replay(dataset, position):
    """Two separate implementations of the rule must find the same total gap everywhere."""
    replay = {
        pair: sum(gap for _, gap in gaps) for pair, gaps in gaps_by_pair(dataset.events).items()
    }
    gold = position.groupby(["warehouse_id", "product_id"])["gap_units"].sum()
    assert {pair: int(total) for pair, total in gold.items()} == replay


def test_answer_check_passes_on_generated_data(dataset, position):
    time_of = dict(zip(dataset.events["event_id"], dataset.events["event_time"], strict=True))
    losses = planted_losses(dataset.answer_key, time_of)
    checks = check_gaps(position, losses)
    assert all(checks.values()), checks


def test_answer_check_notices_a_missing_loss(dataset, position):
    """If the answer key forgot a big loss, the check must fail."""
    time_of = dict(zip(dataset.events["event_id"], dataset.events["event_time"], strict=True))
    losses = planted_losses(dataset.answer_key, time_of)
    biggest_pair = losses.groupby(["warehouse_id", "product_id"])["units"].sum().idxmax()
    without = losses[
        (losses["warehouse_id"] != biggest_pair[0]) | (losses["product_id"] != biggest_pair[1])
    ]
    assert losses.groupby(["warehouse_id", "product_id"])["units"].sum().max() > NOISE_TOLERANCE
    assert not all(check_gaps(position, without).values())


def test_honest_world_has_only_noise(position):
    honest = positions_for(generate(replace(SHRINK, plant_shrink=False)))
    empty = pd.DataFrame(columns=["warehouse_id", "product_id", "time", "units"])
    checks = check_gaps(honest, empty)
    assert checks["gaps away from planted shrink are only small counting noise"]
