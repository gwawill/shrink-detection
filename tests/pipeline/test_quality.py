"""Tests for the data-quality rules and the deliberately broken delivery (T07: FR-5)."""

from collections import Counter
from dataclasses import replace

import pandas as pd
import pytest

from shrink.generator import GeneratorConfig, generate
from shrink.pipeline.quality import REASONS, find_problem
from shrink.shared.events import quantity_ok

CFG = GeneratorConfig(seed=3, days=40, n_products=15, spot_counts_per_warehouse=3)


@pytest.fixture(scope="module")
def dataset():
    return generate(CFG)


@pytest.fixture(scope="module")
def ids(dataset):
    products = set(dataset.world.products["product_id"])
    warehouses = set(dataset.world.warehouses["warehouse_id"])
    return products, warehouses


def test_quantity_rules():
    assert quantity_ok("counted", 0)
    assert not quantity_ok("counted", -1)
    assert quantity_ok("adjusted", -2)
    assert not quantity_ok("adjusted", 0)
    assert quantity_ok("sold", 1)
    assert not quantity_ok("sold", 0)
    assert not quantity_ok("sold", -3)
    assert not quantity_ok("sold", None)


def test_every_reason_has_its_broken_rows(dataset):
    reasons = Counter(row["reason"] for row in dataset.quality_key["broken_rows"])
    assert reasons == {reason: CFG.broken_rows_per_reason for reason in REASONS}


def test_each_broken_row_fails_exactly_the_rule_in_the_key(dataset, ids):
    delivered = dataset.delivered_events.set_index("event_id", drop=False)
    for row in dataset.quality_key["broken_rows"]:
        event = delivered.loc[row["event_id"]].to_dict()
        assert find_problem(event, *ids) == row["reason"], row


def test_every_clean_event_passes_every_rule(dataset, ids):
    problems = [find_problem(row, *ids) for row in dataset.events.to_dict("records")]
    assert set(problems) == {None}


def test_duplicates_are_exact_copies(dataset):
    key = dataset.quality_key
    delivered = dataset.delivered_events
    repeated = delivered[delivered.duplicated("event_id", keep=False)]
    assert sorted(set(repeated["event_id"])) == key["duplicate_event_ids"]
    assert len(repeated) == 2 * key["duplicate_rows"]
    # Each pair is identical in every column.
    assert len(repeated.drop_duplicates()) == key["duplicate_rows"]


def test_delivered_is_clean_plus_duplicates_plus_broken(dataset):
    key = dataset.quality_key
    delivered = dataset.delivered_events
    assert key["clean_events"] == len(dataset.events)
    assert len(delivered) == key["clean_events"] + key["duplicate_rows"] + len(key["broken_rows"])
    broken_ids = {row["event_id"] for row in key["broken_rows"]}
    real = delivered[~delivered["event_id"].isin(broken_ids)].drop_duplicates("event_id")
    pd.testing.assert_frame_equal(
        real.sort_values("event_id").reset_index(drop=True),
        dataset.events.sort_values("event_id").reset_index(drop=True),
    )


def test_delivery_problems_do_not_change_the_truth(dataset):
    """Delivery uses its own random stream, so the clean events and answer key stay the same."""
    other = generate(replace(CFG, duplicate_rate=0.01, broken_rows_per_reason=2))
    pd.testing.assert_frame_equal(other.events, dataset.events)
    assert other.answer_key == dataset.answer_key
