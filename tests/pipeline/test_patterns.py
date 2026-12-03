"""Tests for the four pattern checks and the combined findings (T10: FR-8, SC-2)."""

import pandas as pd
import pytest
from positions import event_times, positions_for

from shrink.generator import GeneratorConfig, generate
from shrink.pipeline.answer_check import planted_losses, visible_losses
from shrink.pipeline.detection import find_gap_findings
from shrink.pipeline.patterns import (
    ALL_FINDING_COLUMNS,
    build_findings,
    false_alarms,
    scenario_matches,
    transfer_mismatches,
)

PATTERN_EVENT_TYPES = ["adjusted", "transferred_out", "transferred_in", "received", "counted"]


def run_t10(cfg: GeneratorConfig):
    """Everything the 04_detection notebook does, in plain pandas."""
    dataset = generate(cfg)
    position = positions_for(dataset)
    gap_findings = find_gap_findings(position)
    events = dataset.events[dataset.events["event_type"].isin(PATTERN_EVENT_TYPES)].merge(
        dataset.world.products[["product_id", "unit_price"]]
    )
    findings = build_findings(
        gap_findings, events, position, dataset.world.products, dataset.world.employees
    )
    losses = planted_losses(dataset.answer_key, event_times(dataset))
    true_products = set(visible_losses(position, losses).index)
    return dataset, findings, true_products


SHRINK = GeneratorConfig(seed=11, days=120, n_products=40, spot_counts_per_warehouse=6)


@pytest.fixture(scope="module")
def t10():
    return run_t10(SHRINK)


def test_findings_have_the_combined_columns(t10):
    _, findings, _ = t10
    assert list(findings.columns) == ALL_FINDING_COLUMNS
    assert findings["finding_id"].is_unique


def test_all_four_scenarios_are_found_with_the_right_pattern(t10):
    dataset, findings, _ = t10
    assert scenario_matches(findings, dataset.answer_key) == {
        "S1": True,
        "S2": True,
        "S3": True,
        "S4": True,
    }


def test_false_alarms_are_under_ten_percent(t10):
    dataset, findings, true_products = t10
    wrong = false_alarms(findings, dataset.answer_key, true_products)
    assert len(wrong) / len(findings) < 0.10, wrong


def test_product_findings_are_explained(t10):
    """Every product finding is explained by a pattern, except break-ins (S6, T66): no
    pattern explains them, so they are rightly left "unexplained"."""
    dataset, findings, _ = t10
    s6 = next(s for s in dataset.answer_key["scenarios"] if s["scenario_id"] == "S6")
    broken_into = {(i["warehouse_id"], i["product_id"]) for i in s6["incidents"]}
    product = findings[findings["level"] == "product"]
    assert len(product) > 0
    unexplained = product[product["pattern"] == "unexplained"]
    pairs = set(zip(unexplained["warehouse_id"], unexplained["product_id"], strict=True))
    assert pairs <= broken_into


def test_every_pattern_finding_has_a_size(t10):
    _, findings, _ = t10
    pattern = findings[findings["level"] != "product"]
    assert (pattern["units"] > 0).all()
    assert (pattern["value"] > 0).all()


def test_the_flagged_employee_has_an_anomaly_score(t10):
    _, findings, _ = t10
    employee = findings[findings["pattern"] == "employee_writeoffs"]
    assert len(employee) == 1
    assert employee["anomaly_score"].notna().all()


def test_an_honest_world_raises_no_pattern_findings():
    honest = generate(GeneratorConfig(seed=5, days=90, n_products=30, plant_shrink=False))
    position = positions_for(honest)
    events = honest.events.merge(honest.world.products[["product_id", "unit_price"]])
    findings = build_findings(
        find_gap_findings(position),
        events[events["event_type"].isin(PATTERN_EVENT_TYPES)],
        position,
        honest.world.products,
        honest.world.employees,
    )
    assert findings.empty, findings


def test_transfer_mismatch_on_hand_made_transfers():
    def leg(transfer_id, kind, warehouse_id, quantity):
        return {
            "transfer_id": transfer_id,
            "event_type": kind,
            "warehouse_id": warehouse_id,
            "product_id": "P001",
            "quantity": quantity,
            "event_time": pd.Timestamp("2025-03-01 10:00"),
            "unit_price": 10.0,
        }

    events = pd.DataFrame(
        [
            *[leg(f"T{i}", "transferred_out", "W1", 10) for i in range(4)],
            *[leg(f"T{i}", "transferred_in", "W4", 8) for i in range(3)],  # 3 arrive short
            leg("T3", "transferred_in", "W4", 10),
            leg("T9", "transferred_out", "W2", 5),
            leg("T9", "transferred_in", "W3", 4),  # only 1 short on this route
        ]
    )
    found = transfer_mismatches(events)
    assert len(found) == 1
    row = found.iloc[0]
    assert (row["warehouse_id"], row["to_warehouse_id"]) == ("W1", "W4")
    assert (row["events"], row["units"], row["value"]) == (3, 6, 60.0)
