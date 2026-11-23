"""Tests for the secret fifth scenario, S5 return fraud (T30)."""

import json
from dataclasses import replace

import pandas as pd
import pytest

from shrink.generator import GeneratorConfig, generate, write_dataset
from shrink.pipeline.answer_check import merge_hidden, planted_losses
from shrink.pipeline.patterns import false_alarms, hidden_found_as_unexplained
from shrink.upload.sync import local_files

# Small, but long enough for every scenario window to hold some days.
SMALL = GeneratorConfig(days=60, n_products=40, live_days=2)


@pytest.fixture(scope="module")
def plain():
    return generate(SMALL)


@pytest.fixture(scope="module")
def hidden():
    return generate(replace(SMALL, plant_hidden=True))


def without_ids(key):
    return [
        {
            **s,
            "incidents": [{k: v for k, v in i.items() if k != "event_id"} for i in s["incidents"]],
        }
        for s in key["scenarios"]
    ]


def test_the_four_old_scenarios_do_not_change(plain, hidden):
    assert without_ids(plain.answer_key) == without_ids(hidden.answer_key)


def test_only_fake_returns_are_added(plain, hidden):
    columns = [c for c in plain.events.columns if c != "event_id"]
    merged = hidden.events[columns].merge(plain.events[columns], how="left", indicator=True)
    extra = hidden.events[(merged["_merge"] == "left_only").to_numpy()]
    s5 = hidden.hidden_key["scenarios"][0]
    assert len(extra) == len(s5["incidents"]) > 0
    assert set(extra["event_type"]) == {"returned"}
    assert set(extra["employee_id"]) == {s5["employee_id"]}
    assert set(extra["warehouse_id"]) == {s5["warehouse_id"]} == {"W4"}
    assert set(extra["product_id"]) <= set(s5["product_ids"])


def test_the_secret_stays_out_of_the_public_answer_key(hidden):
    assert [s["scenario_id"] for s in hidden.answer_key["scenarios"]] == ["S1", "S2", "S3", "S4"]
    assert hidden.hidden_key["scenarios"][0]["type"] == "return_fraud"


def test_hidden_products_are_not_in_the_expensive_band(hidden):
    s5 = hidden.hidden_key["scenarios"][0]
    prices = hidden.world.products.set_index("product_id")["unit_price"]
    assert prices[s5["product_ids"]].max() < prices.quantile(0.9)


def test_event_ids_stay_unique_and_columns_keep_their_types(plain, hidden):
    ids = pd.concat([hidden.events["event_id"], hidden.live_events["event_id"]])
    assert ids.is_unique
    assert dict(hidden.events.dtypes) == dict(plain.events.dtypes)


def test_switched_off_by_default(plain):
    assert plain.hidden_key is None


def test_the_secret_key_is_written_and_uploaded_to_hidden(hidden, tmp_path):
    paths = write_dataset(hidden, tmp_path)
    saved = json.loads(paths["answer_key_hidden"].read_text(encoding="utf-8"))
    assert saved == json.loads(json.dumps(hidden.hidden_key))
    public = json.loads((tmp_path / "answer_key.json").read_text(encoding="utf-8"))
    assert "S5" not in {s["scenario_id"] for s in public["scenarios"]}
    assert "_hidden/answer_key_hidden.json" in local_files(tmp_path)


def test_answer_checks_count_s5_as_planted(hidden):
    key = merge_hidden(hidden.answer_key, hidden.hidden_key)
    s4_times = dict(zip(hidden.events["event_id"], hidden.events["event_time"], strict=True))
    losses = planted_losses(key, s4_times)
    s5 = hidden.hidden_key["scenarios"][0]
    at_w4 = losses[losses["warehouse_id"] == "W4"]
    assert at_w4["units"].sum() == s5["units_lost"]

    # An "unexplained" product finding at a hidden product is planted, not a false alarm.
    product = s5["product_ids"][0]
    findings = pd.DataFrame(
        {
            "finding_id": ["G-1"],
            "level": ["product"],
            "pattern": ["unexplained"],
            "warehouse_id": ["W4"],
            "product_id": [product],
            "employee_id": [None],
            "dock_id": [None],
            "to_warehouse_id": [None],
        }
    )
    assert false_alarms(findings, key, {("W4", product)}).empty
    assert hidden_found_as_unexplained(findings, key, {("W4", product)}) == (1, 1)
