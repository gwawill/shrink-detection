"""Tests for the gap rules and their score against the answer key (T09: FR-7)."""

import pandas as pd
import pytest
from positions import event_times, positions_for

from shrink.generator import GeneratorConfig, generate
from shrink.pipeline.answer_check import planted_losses, score_findings
from shrink.pipeline.detection import FINDING_COLUMNS, find_gap_findings


def gaps(product_id, *gap_units, price=10.0):
    """Hand-made Gold rows for one product at W1: one count day per gap."""
    return pd.DataFrame(
        {
            "warehouse_id": "W1",
            "product_id": product_id,
            "date": pd.date_range("2025-02-01", periods=len(gap_units), freq="30D").date,
            "gap_units": pd.array(gap_units, dtype="Int64"),
            "gap_value": [g * price for g in gap_units],
        }
    )


def test_rules_on_hand_made_gaps():
    position = pd.concat(
        [
            gaps("P001", 6),  # one large gap
            gaps("P002", 2, 2),  # repeated small gaps, 4 units in total
            gaps("P003", 2, -2),  # a miscount and its reversal: noise
            gaps("P004", 2),  # one small gap: could be noise
            gaps("P005", 1, 1),  # repeated, but only 2 units in total: could be noise
            gaps("P006", 7, 3),  # both rules
        ],
        ignore_index=True,
    )
    findings = find_gap_findings(position).set_index("product_id")
    assert list(find_gap_findings(position).columns) == FINDING_COLUMNS
    assert findings["rules"].to_dict() == {
        "P006": "large_gap,repeated_gap",
        "P001": "large_gap",
        "P002": "repeated_gap",
    }
    assert findings.loc["P006", "gap_units"] == 10
    assert findings.loc["P006", "gap_value"] == 100.0
    assert findings.loc["P002", "short_counts"] == 2
    assert findings.index[0] == "P006"  # biggest dollar loss first


SHRINK = GeneratorConfig(seed=11, days=90, n_products=20, spot_counts_per_warehouse=4)


@pytest.fixture(scope="module")
def dataset():
    return generate(SHRINK)


@pytest.fixture(scope="module")
def scored(dataset):
    position = positions_for(dataset)
    findings = find_gap_findings(position)
    losses = planted_losses(dataset.answer_key, event_times(dataset))
    scoreboard, summary = score_findings(findings, position, losses, dataset.answer_key)
    return findings, scoreboard.set_index("scenario_id"), summary


def test_no_false_alarms_on_generated_data(scored):
    _, _, summary = scored
    assert summary["findings"] > 0
    assert summary["false_alarms"] == 0


def test_every_stolen_product_is_found(scored):
    _, scoreboard, _ = scored
    s1 = scoreboard.loc["S1"]
    assert s1["products_found"] == s1["products_hit"] > 0


def test_most_bad_receiving_losses_are_found(scored):
    _, scoreboard, _ = scored
    s4 = scoreboard.loc["S4"]
    assert s4["products_found"] > 0
    assert s4["share_of_units_found"] >= 0.5


def test_findings_are_only_at_theft_and_receiving_warehouses_or_background_theft(scored, dataset):
    """Gaps come from S1 (W3) and S4 (W5), plus S6 background theft at any warehouse (T64)."""
    findings, _, _ = scored
    s6 = next(s for s in dataset.answer_key["scenarios"] if s["scenario_id"] == "S6")
    background = {(i["warehouse_id"], i["product_id"]) for i in s6["incidents"]}
    elsewhere = findings[~findings["warehouse_id"].isin(["W3", "W5"])]
    pairs = set(zip(elsewhere["warehouse_id"], elsewhere["product_id"], strict=True))
    assert pairs <= background
