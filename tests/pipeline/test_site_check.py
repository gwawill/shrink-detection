"""Tests for the site-level check on hand-made break-ins (T65: FR-47, NFR-21)."""

from datetime import date

import pandas as pd
import pytest

from shrink.generator import GeneratorConfig, generate
from shrink.pipeline.site_check import (
    break_ins_from_notes,
    crime_ratios,
    site_check,
    summary_lines,
)
from shrink.rag.notes import make_briefs, write_notes

START, END = date(2025, 1, 1), date(2025, 3, 31)  # 90 days: 60 to learn, 30 to test
RATIOS = {"W1": 3.0, "W2": 1.0}


def break_ins(*rows):
    return pd.DataFrame(
        [(w, date.fromisoformat(d)) for w, d in rows], columns=["warehouse_id", "date"]
    )


def test_the_split_keeps_the_last_third_for_testing():
    result = site_check(break_ins(("W1", "2025-03-01")), RATIOS, START, END)
    assert (result["train_days"], result["test_days"]) == (60, 30)
    assert result["split_date"] == date(2025, 3, 2)


def test_both_forecasts_on_a_hand_made_example():
    """Four break-ins while learning (60 days): 4 / 60 * 30 = 2 expected while testing. Equal
    gives each site 1; crime-scaled gives W1 three quarters (1.5) and W2 a quarter (0.5)."""
    history = break_ins(
        ("W1", "2025-01-10"),
        ("W1", "2025-01-20"),
        ("W1", "2025-02-05"),
        ("W2", "2025-02-15"),
        ("W1", "2025-03-10"),  # testing: W1 has 2, W2 has none
        ("W1", "2025-03-20"),
    )
    result = site_check(history, RATIOS, START, END)
    sites = result["sites"].set_index("warehouse_id")
    assert sites["train_break_ins"].to_dict() == {"W1": 3, "W2": 1}
    assert sites["test_break_ins"].to_dict() == {"W1": 2, "W2": 0}
    assert sites["equal_forecast"].to_dict() == pytest.approx({"W1": 1.0, "W2": 1.0})
    assert sites["crime_forecast"].to_dict() == pytest.approx({"W1": 1.5, "W2": 0.5})
    # Equal is off by 1 at both sites; crime-scaled by 0.5 at both.
    assert (result["equal_error"], result["crime_error"]) == (1.0, 0.5)
    assert result["better"] == "crime-scaled"


def test_the_equal_forecast_can_win():
    """The check reports what happened, even when crime does not help."""
    history = break_ins(
        ("W1", "2025-01-10"), ("W2", "2025-01-20"), ("W2", "2025-03-10"), ("W2", "2025-03-20")
    )
    result = site_check(history, RATIOS, START, END)
    assert result["better"] == "equal"


def test_sites_without_figures_and_days_outside_the_history_are_left_out():
    history = break_ins(("W9", "2025-01-10"), ("W1", "2024-12-31"), ("W1", "2025-04-01"))
    result = site_check(history, RATIOS, START, END)
    assert result["train_break_ins"] == result["test_break_ins"] == 0
    assert list(result["sites"]["warehouse_id"]) == ["W1", "W2"]


def test_one_site_is_not_enough():
    with pytest.raises(ValueError, match="two sites"):
        site_check(break_ins(), {"W1": 1.0}, START, END)


def test_the_printout_states_the_assumption_and_the_warning():
    result = site_check(break_ins(("W1", "2025-01-10")), RATIOS, START, END)
    lines = summary_lines(result)
    assert any(line.startswith("Simulated assumption") for line in lines)
    assert any(line.startswith("Weak evidence: 2 sites and 1 break-ins") for line in lines)
    assert any("equal forecast" in line and "crime-scaled forecast" in line for line in lines)


def test_crime_ratios_skip_cities_without_figures():
    warehouses = pd.DataFrame({"warehouse_id": ["W1", "W2"], "city": ["Memphis", "Nowhere"]})
    crime = {"cities": {"Memphis": {"ratio_to_us": 3.24}}}
    assert crime_ratios(warehouses, crime) == {"W1": 3.24}


def test_break_ins_are_read_from_the_security_notes_only():
    """The real notes: the check finds exactly the break-ins, from titles and dates alone."""
    dataset = generate(GeneratorConfig(days=360, n_products=40, live_days=2))
    briefs = make_briefs(dataset.answer_key, dataset.world.products, dataset.world.warehouses, 42)
    notes = write_notes(briefs, lambda system, user: "text")  # a stand-in for the chat model
    found = break_ins_from_notes(notes)
    s6 = next(s for s in dataset.answer_key["scenarios"] if s["scenario_id"] == "S6")
    assert len(found) == len(s6["break_ins"]) > 0
    assert list(found["warehouse_id"]) == [b["warehouse_id"] for b in s6["break_ins"]]
