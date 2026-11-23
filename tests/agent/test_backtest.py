"""Tests for backtesting a candidate rule (T30), on small made-up gap tables."""

from datetime import date

import pandas as pd
import pytest

from shrink.agent.backtest import MIN_GAP_UNITS, Period, backtest, known_pairs, split_periods

MAY = Period("test", date(2025, 5, 1), date(2025, 5, 31))


def positions(*rows):
    """rows: (warehouse, product, day, gap_units, gap_value)."""
    return pd.DataFrame(
        rows, columns=["warehouse_id", "product_id", "date", "gap_units", "gap_value"]
    )


def flags(*pairs):
    return pd.DataFrame(pairs, columns=["warehouse_id", "product_id"])


GAPS = positions(
    ("W4", "P016", date(2025, 5, 3), 4, 600.0),  # unexplained loss
    ("W4", "P035", date(2025, 5, 10), 3, 450.0),  # unexplained loss
    ("W3", "P009", date(2025, 5, 7), 5, 1200.0),  # explained by an existing rule
    ("W1", "P100", date(2025, 5, 7), 1, 20.0),  # counting noise: below MIN_GAP_UNITS
    ("W4", "P016", date(2025, 3, 1), 9, 1350.0),  # outside the period
)
KNOWN = {("W3", "P009")}


def test_a_perfect_rule_scores_full_marks():
    scores = backtest(flags(("W4", "P016"), ("W4", "P035")), GAPS, KNOWN, MAY)
    assert scores.precision == 1.0
    assert scores.explained_loss == 1.0
    assert scores.overlap == 0.0
    assert scores.unexplained_loss == 1050.0  # March is outside the period


def test_a_rule_that_repeats_an_existing_pattern_has_high_overlap():
    scores = backtest(flags(("W3", "P009")), GAPS, KNOWN, MAY)
    assert scores.overlap == 1.0
    assert scores.precision == 1.0  # it is a real gap...
    assert scores.explained_loss == 0.0  # ...but not an unexplained one


def test_false_alarms_lower_precision():
    scores = backtest(flags(("W4", "P016"), ("W1", "P100"), ("W2", "P001")), GAPS, KNOWN, MAY)
    assert scores.precision == pytest.approx(1 / 3)  # noise and an empty pair are not real
    assert scores.explained_loss == pytest.approx(600 / 1050)


def test_duplicate_flags_count_once_and_extra_columns_are_ignored():
    many = pd.DataFrame(
        {"warehouse_id": ["W4"] * 3, "product_id": ["P016"] * 3, "employee_id": ["E1"] * 3}
    )
    assert backtest(many, GAPS, KNOWN, MAY).flagged == 1


def test_no_flags():
    scores = backtest(flags(), GAPS, KNOWN, MAY)
    assert (scores.flagged, scores.precision, scores.explained_loss) == (0, 0.0, 0.0)


def test_noise_threshold():
    assert MIN_GAP_UNITS == 3
    near = positions(("W4", "P016", date(2025, 5, 3), 2, 300.0))
    assert backtest(flags(("W4", "P016")), near, set(), MAY).precision == 0.0


def test_periods_split_two_thirds_and_one_third():
    dev, held = split_periods(date(2025, 1, 1), date(2025, 6, 29))
    assert dev.start == date(2025, 1, 1) and held.end == date(2025, 6, 29)
    assert (held.start - dev.end).days == 1  # no gap, no overlap
    assert 115 <= (dev.end - dev.start).days + 1 <= 125  # about four months


def test_known_pairs_are_labelled_product_findings():
    findings = pd.DataFrame(
        {
            "level": ["product", "product", "warehouse"],
            "pattern": ["one_dock", "unexplained", "expensive_products"],
            "warehouse_id": ["W5", "W4", "W3"],
            "product_id": ["P051", "P016", None],
        }
    )
    assert known_pairs(findings) == {("W5", "P051")}
