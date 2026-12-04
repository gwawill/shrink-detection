"""Tests for the secret fifth scenario, S5 truck over-loading (T30, T54)."""

import json
from dataclasses import replace

import pandas as pd
import pytest
from positions import employees_with_workload, positions_for

from shrink.generator import GeneratorConfig, generate, write_dataset
from shrink.pipeline.answer_check import (
    check_gaps,
    merge_hidden,
    planted_losses,
    visible_losses,
)
from shrink.pipeline.detection import find_gap_findings
from shrink.pipeline.patterns import build_findings, false_alarms, hidden_found_as_unexplained
from shrink.upload.sync import local_files

# Small, but long enough for every scenario window to hold some days and a few full counts.
SMALL = GeneratorConfig(days=90, n_products=40, live_days=2)


@pytest.fixture(scope="module")
def plain():
    return generate(SMALL)


@pytest.fixture(scope="module")
def hidden():
    return generate(replace(SMALL, plant_hidden=True))


@pytest.fixture(scope="module")
def s5(hidden):
    return hidden.hidden_key["scenarios"][0]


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


def test_no_events_are_added_and_only_two_things_change(plain, hidden, s5):
    """Truck over-loading adds no events. It changes who handled some shipments (the loader)
    and lowers some counts; everything else is identical."""
    assert len(hidden.events) == len(plain.events)
    assert (hidden.events["event_id"] == plain.events["event_id"]).all()
    for column in ("event_time", "event_type", "warehouse_id", "product_id", "dock_id"):
        assert hidden.events[column].equals(plain.events[column])

    new_employee = hidden.events["employee_id"] != plain.events["employee_id"]
    moved = hidden.events[new_employee]
    assert set(moved["event_type"]) == {"shipped"}
    assert set(moved["employee_id"]) == {s5["employee_id"]}
    assert set(moved["shift"]) == {"evening"}
    assert set(moved["warehouse_id"]) == {"W4"}
    assert set(moved["product_id"]) <= set(s5["product_ids"])

    new_quantity = hidden.events["quantity"] != plain.events["quantity"]
    lowered = hidden.events[new_quantity]
    assert set(lowered["event_type"]) == {"counted"}
    assert set(lowered["warehouse_id"]) == {"W4"}
    assert set(lowered["product_id"]) <= set(s5["product_ids"])
    assert (lowered["quantity"] < plain.events.loc[new_quantity, "quantity"]).all()


def test_the_loader_handles_every_evening_shipment_of_the_products(hidden, s5):
    window = (s5["start_date"], s5["end_date"])
    shipments = hidden.events[
        (hidden.events["event_type"] == "shipped")
        & (hidden.events["warehouse_id"] == "W4")
        & hidden.events["product_id"].isin(s5["product_ids"])
        & (hidden.events["shift"] == "evening")
        & (hidden.events["event_time"].dt.date.astype(str) >= window[0])
        & (hidden.events["event_time"].dt.date.astype(str) < window[1])
    ]
    assert len(shipments) > 0
    assert set(shipments["employee_id"]) == {s5["employee_id"]}
    # Every incident is one of the loader's shipments, with 1 to 4 extra units.
    by_id = hidden.events.set_index("event_id")
    for incident in s5["incidents"]:
        shipment = by_id.loc[incident["event_id"]]
        assert shipment["event_type"] == "shipped"
        assert shipment["employee_id"] == s5["employee_id"]
        assert 1 <= incident["units"] <= 4


def test_counts_drop_by_exactly_the_units_stolen_before_them(plain, hidden, s5):
    thefts = pd.DataFrame(s5["incidents"]).assign(time=lambda t: pd.to_datetime(t["time"]))
    counts = hidden.events[
        (hidden.events["event_type"] == "counted")
        & (hidden.events["warehouse_id"] == "W4")
        & hidden.events["product_id"].isin(s5["product_ids"])
    ]
    checked = 0
    for index, row in counts.iterrows():
        stolen = thefts[
            (thefts["product_id"] == row["product_id"]) & (thefts["time"] < row["event_time"])
        ]["units"].sum()
        honest = plain.events.at[index, "quantity"]
        # Exactly the stolen units, never cut off at zero: the loader only takes units the
        # shelf really has, so the gaps add up to the answer key.
        assert row["quantity"] == honest - stolen
        assert row["quantity"] >= 1 or honest == 0
        checked += stolen > 0
    assert checked > 0  # some counts really were lowered


def test_gold_gaps_add_up_to_the_answer_key(hidden):
    """The same check 03_gold runs: the gaps at every planted product, S5 included, add up to
    the answer key, and gaps elsewhere are only counting noise."""
    key = merge_hidden(hidden.answer_key, hidden.hidden_key)
    times = dict(zip(hidden.events["event_id"], hidden.events["event_time"], strict=True))
    checks = check_gaps(positions_for(hidden), planted_losses(key, times))
    assert all(checks.values()), checks


def test_the_four_patterns_leave_it_unexplained(hidden, s5):
    """None of the detection patterns watches outgoing shipments, so S5's losses must show up
    as "unexplained" product findings: the explorer's starting point."""
    position = positions_for(hidden)
    gap_findings = find_gap_findings(position)
    types = ["adjusted", "transferred_out", "transferred_in", "received", "counted"]
    events = hidden.events[hidden.events["event_type"].isin(types)].merge(
        hidden.world.products[["product_id", "unit_price"]]
    )
    findings = build_findings(
        gap_findings, events, position, hidden.world.products, employees_with_workload(hidden)
    )
    at_s5 = findings[
        (findings["level"] == "product")
        & (findings["warehouse_id"] == "W4")
        & findings["product_id"].isin(s5["product_ids"])
    ]
    assert len(at_s5) > 0
    assert set(at_s5["pattern"]) == {"unexplained"}
    # No pattern finding points at W4 because of it.
    patterns_at_w4 = findings[(findings["level"] != "product") & (findings["warehouse_id"] == "W4")]
    assert patterns_at_w4.empty


def test_the_secret_stays_out_of_the_public_answer_key(hidden, s5):
    public = [s["scenario_id"] for s in hidden.answer_key["scenarios"]]
    assert public == ["S1", "S2", "S3", "S4", "S6"]  # S6, break-ins, is public (T66)
    assert s5["type"] == "truck_overloading"
    assert s5["units_lost"] == sum(i["units"] for i in s5["incidents"]) > 0


def test_hidden_products_are_not_in_the_expensive_band(hidden, s5):
    prices = hidden.world.products.set_index("product_id")["unit_price"]
    assert prices[s5["product_ids"]].max() < prices.quantile(0.9)


def test_live_days_carry_no_new_loss(hidden, s5):
    last_incident = max(pd.Timestamp(i["time"]) for i in s5["incidents"])
    assert last_incident < hidden.live_events["event_time"].min()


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


def test_answer_checks_count_s5_as_planted(hidden, s5):
    key = merge_hidden(hidden.answer_key, hidden.hidden_key)
    times = dict(zip(hidden.events["event_id"], hidden.events["event_time"], strict=True))
    losses = planted_losses(key, times)
    # S6 break-ins (T66) can also hit W4, but never S5's products.
    at_s5 = losses[(losses["warehouse_id"] == "W4") & losses["product_id"].isin(s5["product_ids"])]
    assert at_s5["units"].sum() == s5["units_lost"]

    # The losses counts could see match the gaps in the Gold-style positions.
    position = positions_for(hidden)
    visible = visible_losses(position, losses)
    assert any(pair[0] == "W4" for pair in visible.index)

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
