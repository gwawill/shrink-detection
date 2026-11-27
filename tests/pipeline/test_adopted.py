"""Tests for adopted rules in detection (T41), on a small made-up findings table."""

from datetime import date

import pandas as pd

from shrink.pipeline.adopted import AdoptedRule, apply_adopted_rules
from shrink.pipeline.patterns import ALL_FINDING_COLUMNS, false_alarms, hidden_found_as_unexplained


def product(warehouse, product_id, pattern, units, value):
    row = dict.fromkeys(ALL_FINDING_COLUMNS)
    row.update(
        finding_id=f"G-{warehouse}-{product_id}",
        level="product",
        pattern=pattern,
        warehouse_id=warehouse,
        product_id=product_id,
        rules="repeated_gap",
        first_date=date(2025, 3, 1),
        last_date=date(2025, 6, 1),
        events=2,
        units=units,
        value=value,
    )
    return row


FINDINGS = pd.DataFrame(
    [
        product("W4", "P016", "unexplained", 5, 750.0),  # return fraud, no built-in rule knows it
        product("W4", "P035", "unexplained", 3, 450.0),
        product("W3", "P009", "expensive_products", 6, 1500.0),  # already explained
        product("W2", "P100", "unexplained", 3, 30.0),  # not planted: a false alarm
    ],
    columns=ALL_FINDING_COLUMNS,
)
RETURNS = AdoptedRule(2, "Returns without sales", "Returns nobody bought.", set())


def with_flags(*pairs):
    return AdoptedRule(RETURNS.check_id, RETURNS.name, RETURNS.hypothesis, set(pairs))


def test_an_adopted_rule_explains_unexplained_losses_and_gets_its_own_finding():
    rule = with_flags(("W4", "P016"), ("W4", "P035"), ("W3", "P009"), ("W4", "P999"))
    out = apply_adopted_rules(FINDINGS, [rule])
    products = out[out["level"] == "product"].set_index("product_id")
    assert products.loc["P016", "pattern"] == "discovered"
    assert products.loc["P016", "rules"] == "repeated_gap; rule 2: Returns without sales"
    # A loss a known pattern already explains keeps that explanation.
    assert products.loc["P009", "pattern"] == "expensive_products"
    assert products.loc["P100", "pattern"] == "unexplained"  # not flagged

    (summary,) = out[out["level"] == "rule"].to_dict("records")
    assert (summary["finding_id"], summary["pattern"], summary["rules"]) == (
        "R-2",
        "discovered",
        "rule 2: Returns without sales",
    )
    assert summary["warehouse_id"] is None  # it flags places in W3 and W4
    assert (summary["units"], summary["value"]) == (14, 2700.0)  # P016 + P035 + P009
    assert "flags 4 place(s); 3 of them have a stock loss" in summary["evidence"]
    assert "2 of those losses had no other explanation" in summary["evidence"]


def test_without_adopted_rules_nothing_changes():
    pd.testing.assert_frame_equal(apply_adopted_rules(FINDINGS, []), FINDINGS)


def test_a_retired_rule_is_simply_not_passed_in_and_leaves_no_trace():
    """SC-19: the notebook only passes adopted rules, so a retired one produces nothing."""
    out = apply_adopted_rules(FINDINGS, [])
    assert "discovered" not in set(out["pattern"]) and "rule" not in set(out["level"])


ANSWER_KEY = {
    "scenarios": [
        {"scenario_id": "S1", "warehouse_id": "W3"},
        {"scenario_id": "S2", "employee_id": "EMP010"},
        {"scenario_id": "S3", "from_warehouse_id": "W1", "to_warehouse_id": "W4"},
        {"scenario_id": "S4", "warehouse_id": "W5", "dock_id": "W5-D2"},
        {"scenario_id": "S5", "warehouse_id": "W4", "product_ids": ["P016", "P035"]},
    ]
}
TRUE_PRODUCTS = {("W4", "P016"), ("W4", "P035"), ("W3", "P009")}


def test_the_checks_count_discovered_s5_losses_as_found():
    """SC-20: catching the secret scenario must not turn the existing checks red."""
    out = apply_adopted_rules(FINDINGS, [with_flags(("W4", "P016"), ("W4", "P035"))])
    assert hidden_found_as_unexplained(out, ANSWER_KEY, TRUE_PRODUCTS) == (2, 2)
    wrong = false_alarms(out, ANSWER_KEY, TRUE_PRODUCTS)
    assert list(wrong["finding_id"]) == ["G-W2-P100"]  # the rule's own finding is not an alarm


def test_a_rule_that_explains_nothing_real_is_a_false_alarm():
    out = apply_adopted_rules(FINDINGS, [with_flags(("W2", "P100"))])
    wrong = false_alarms(out, ANSWER_KEY, TRUE_PRODUCTS)
    assert set(wrong["finding_id"]) == {"G-W2-P100", "R-2"}
