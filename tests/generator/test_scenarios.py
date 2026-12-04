"""Tests for the planted shrink scenarios and the answer key (T04: FR-2).

Counting noise is switched off here, so every gap at a count must come from a planted scenario,
and the numbers must match the answer key exactly.
"""

import hashlib
from collections import defaultdict

import pandas as pd
import pytest
from replay import gaps_by_pair

from shrink.generator import GeneratorConfig, generate, write_dataset

SHRINK = GeneratorConfig(
    seed=11,
    days=90,
    n_warehouses=5,
    n_products=20,
    spot_counts_per_warehouse=4,
    miscount_rate=0.0,
)


@pytest.fixture(scope="module")
def dataset():
    return generate(SHRINK)


@pytest.fixture(scope="module")
def events(dataset):
    """History and live events: a transfer sent on the last history day can arrive live."""
    every = pd.concat([dataset.events, dataset.live_events], ignore_index=True)
    return every.set_index("event_id", drop=False)


@pytest.fixture(scope="module")
def scenarios(dataset):
    return {s["scenario_id"]: s for s in dataset.answer_key["scenarios"]}


def in_window(timestamp: pd.Timestamp, scenario: dict) -> bool:
    return scenario["start_date"] <= timestamp.date().isoformat() <= scenario["end_date"]


def test_answer_key_has_the_four_scenarios_and_break_ins(scenarios):
    """S1 to S4, plus S6 break-ins (T66), the simulated assumption."""
    assert [s["type"] for s in scenarios.values()] == [
        "night_theft",
        "fraudulent_adjustments",
        "transfer_leakage",
        "receiving_errors",
        "break_ins",
    ]
    for s in scenarios.values():
        assert len(s["incidents"]) > 0, s["scenario_id"]
        assert s["units_lost"] > 0, s["scenario_id"]
        assert s["value_lost"] > 0, s["scenario_id"]


def test_same_seed_gives_identical_files_and_answer_key(tmp_path):
    def hashes(paths):
        return {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()}

    first = write_dataset(generate(SHRINK), tmp_path / "first")
    second = write_dataset(generate(SHRINK), tmp_path / "second")
    assert "answer_key" in first
    assert hashes(first) == hashes(second)


def test_night_theft_matches_the_answer_key(scenarios):
    s1 = scenarios["S1"]
    assert s1["warehouse_id"] == "W3"
    for incident in s1["incidents"]:
        when = pd.Timestamp(incident["time"])
        assert incident["product_id"] in s1["product_ids"]
        assert when.hour >= 22 or when.hour < 5, "theft must happen on the night shift"
        assert incident["units"] > 0
    assert s1["units_lost"] == sum(i["units"] for i in s1["incidents"])


def test_fraudulent_adjustments_match_the_answer_key(events, scenarios):
    s2 = scenarios["S2"]
    for incident in s2["incidents"]:
        event = events.loc[incident["event_id"]]
        assert event["event_type"] == "adjusted"
        assert event["warehouse_id"] == s2["warehouse_id"] == "W2"
        assert event["employee_id"] == s2["employee_id"]
        assert event["shift"] == s2["shift"]
        assert event["quantity"] == -incident["units"] < 0
        assert in_window(event["event_time"], s2)
    assert s2["units_lost"] == sum(i["units"] for i in s2["incidents"])


def test_fraudster_writes_off_more_than_colleagues(events, scenarios):
    """S2 (T68) is quiet, but the fraudster still writes off clearly more than colleagues. The
    full-size rate against colleagues is tested in test_fake_writeoffs.py."""
    adjustments = events[events["event_type"] == "adjusted"]
    per_employee = adjustments["employee_id"].value_counts()
    fraudster = scenarios["S2"]["employee_id"]
    others = per_employee.drop(fraudster)
    assert per_employee[fraudster] > 2 * others.median()


def test_transfer_leakage_matches_the_answer_key(events, scenarios):
    s3 = scenarios["S3"]
    transfers = events[events["transfer_id"].notna()]
    for incident in s3["incidents"]:
        legs = transfers[transfers["transfer_id"] == incident["transfer_id"]]
        out = legs[legs["event_type"] == "transferred_out"].iloc[0]
        arrived = legs[legs["event_type"] == "transferred_in"].iloc[0]
        assert out["warehouse_id"] == s3["from_warehouse_id"] == "W1"
        assert arrived["warehouse_id"] == s3["to_warehouse_id"] == "W4"
        assert out["quantity"] == incident["units_sent"]
        assert arrived["quantity"] == incident["units_received"] < incident["units_sent"]
        assert in_window(out["event_time"], s3)
    total = sum(i["units_sent"] - i["units_received"] for i in s3["incidents"])
    assert s3["units_lost"] == total


def test_transfers_outside_the_scenario_arrive_complete(events, scenarios):
    leaked = {i["transfer_id"] for i in scenarios["S3"]["incidents"]}
    transfers = events[events["transfer_id"].notna() & ~events["transfer_id"].isin(leaked)]
    sent = transfers[transfers["event_type"] == "transferred_out"].set_index("transfer_id")
    received = transfers[transfers["event_type"] == "transferred_in"].set_index("transfer_id")
    assert (sent.loc[received.index, "quantity"] == received["quantity"]).all()


def test_receiving_errors_match_the_answer_key(events, scenarios):
    s4 = scenarios["S4"]
    for incident in s4["incidents"]:
        event = events.loc[incident["event_id"]]
        assert event["event_type"] == "received"
        assert event["warehouse_id"] == s4["warehouse_id"] == "W5"
        assert event["dock_id"] == s4["dock_id"] == "W5-D2"
        assert event["quantity"] == incident["units_recorded"] > incident["units_arrived"]
        assert in_window(event["event_time"], s4)


def test_count_gaps_add_up_to_the_planted_losses(dataset, events, scenarios):
    """Theft (S1), bad receiving (S4) and break-ins (S6, T66) make the books show more
    than the shelf. With no counting noise, the gaps found at counts must add up exactly to those
    losses. Losses after a product's last count are not visible yet, so they are left out. S2 and
    S3 leave no gap."""
    losses: dict[tuple[str, str], list] = defaultdict(list)
    for i in scenarios["S1"]["incidents"]:
        losses[("W3", i["product_id"])].append((pd.Timestamp(i["time"]), i["units"]))
    for i in scenarios["S4"]["incidents"]:
        event = events.loc[i["event_id"]]
        short = i["units_recorded"] - i["units_arrived"]
        losses[("W5", i["product_id"])].append((event["event_time"], short))
    for i in scenarios["S6"]["incidents"]:
        losses[(i["warehouse_id"], i["product_id"])].append((pd.Timestamp(i["time"]), i["units"]))

    gaps = gaps_by_pair(dataset.events)
    assert len(gaps) == SHRINK.n_warehouses * SHRINK.n_products
    for pair, pair_gaps in gaps.items():
        last_count = max(when for when, _ in pair_gaps)
        expected = sum(units for when, units in losses.get(pair, []) if when < last_count)
        assert sum(gap for _, gap in pair_gaps) == expected, pair


def test_planted_shrink_ends_before_the_live_days(dataset, scenarios):
    """Gold and detection check the answer key after Silver adds the live days (T20). That only
    works if every planted incident is in the history, never in the live events."""
    first_live_day = (SHRINK.start_date + pd.Timedelta(days=SHRINK.days)).isoformat()
    assert all(s["end_date"] < first_live_day for s in scenarios.values())
    live_ids = set(dataset.live_events["event_id"])
    planted_ids = {
        incident["event_id"]
        for s in scenarios.values()
        for incident in s["incidents"]
        if "event_id" in incident
    }
    assert planted_ids and not planted_ids & live_ids
