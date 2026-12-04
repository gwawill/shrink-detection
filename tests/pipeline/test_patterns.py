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
    many_small_losses,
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


def test_many_small_losses_on_hand_made_gaps():
    """FR-50: W3 has 14 products a little short; the other warehouses have one each. A miscount
    and its reversal add up to nothing, a single large gap is a different story, and a product
    a flagged dock explains is left out."""

    def gaps(warehouse_id, product_id, *units):
        return pd.DataFrame(
            {
                "warehouse_id": warehouse_id,
                "product_id": product_id,
                "date": pd.date_range("2025-02-01", periods=len(units), freq="20D").date,
                "gap_units": pd.array(units, dtype="Int64"),
                "gap_value": [u * 50.0 for u in units],
            }
        )

    rows = [gaps("W3", f"P{i:03d}", 1, 0, 1) for i in range(14)]  # 2 units short each
    rows += [gaps("W3", "P100", 2, -2), gaps("W3", "P101", 30), gaps("W3", "P102", 2)]
    rows += [gaps(w, "P001", 1) for w in ("W1", "W2", "W4", "W5")]
    position = pd.concat(rows, ignore_index=True)
    products = pd.DataFrame(
        {
            "product_id": [f"P{i:03d}" for i in range(103)],
            "category": ["running shoes"] * 50 + ["equipment"] * 53,
        }
    )
    found, explained = many_small_losses(position, products, dock_explained={("W3", "P102")})
    assert list(found["warehouse_id"]) == ["W3"]
    row = found.iloc[0]
    assert (row["pattern"], row["units"], row["events"]) == ("many_small_losses", 28, 28)
    assert "14 products came up a little short" in row["evidence"]
    assert "median of 1 at the other warehouses" in row["evidence"]
    assert "100% of them are shoes or accessories, against 49% of the range" in row["evidence"]
    assert explained == {("W3", f"P{i:03d}") for i in range(14)}

    # Fewer than SMALL_LOSS_MIN_PRODUCTS short products is not enough, however few the peers.
    few = position[~position["product_id"].isin([f"P{i:03d}" for i in range(3, 14)])]
    assert many_small_losses(few, products, set())[0].empty
