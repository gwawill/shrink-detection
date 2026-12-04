"""Tests for S2, quiet fake write-offs, and the retuned write-off check (T68: FR-49, FR-51)."""

import pandas as pd
import pytest
from positions import employees_with_workload

from shrink.generator import GeneratorConfig, generate
from shrink.generator.scenarios import FRAUD_SHIFT_CHANCE
from shrink.pipeline.patterns import EASY_TO_SELL, employee_writeoffs


def writeoff_check(dataset) -> pd.DataFrame:
    events = dataset.events[dataset.events["event_type"] == "adjusted"].merge(
        dataset.world.products[["product_id", "unit_price"]]
    )
    return employee_writeoffs(events, employees_with_workload(dataset), dataset.world.products)


@pytest.fixture(scope="module")
def s2(full):
    return full.answer_key["scenarios"][1]


def test_fakes_come_on_some_evening_shifts_and_are_small(full, s2):
    """FR-49: one write-off of 1 or 2 units on about one evening shift in seven, by the same
    evening-shift employee at W2, leaning towards small, easy-to-sell products."""
    events = full.events.set_index("event_id")
    fakes = events.loc[[i["event_id"] for i in s2["incidents"]]]
    assert (fakes["employee_id"] == s2["employee_id"]).all()
    assert (fakes["shift"] == "evening").all() and (fakes["warehouse_id"] == "W2").all()
    assert set(-fakes["quantity"]) <= {1, 2}
    days = (pd.Timestamp(s2["end_date"]) - pd.Timestamp(s2["start_date"])).days + 1
    assert len(fakes) / days == pytest.approx(FRAUD_SHIFT_CHANCE, abs=0.07)
    category = full.world.products.set_index("product_id")["category"]
    easy = fakes["product_id"].map(category).isin(EASY_TO_SELL).mean()
    assert easy > category.isin(EASY_TO_SELL).mean() + 0.15


def test_the_fraudster_is_two_to_three_and_a_half_times_colleagues(full, s2):
    """FR-49: about two to three times colleagues at the same warehouse, not ten times."""
    adjusted = full.events[(full.events["event_type"] == "adjusted")]
    at_w2 = adjusted[adjusted["warehouse_id"] == "W2"]["employee_id"].value_counts()
    colleagues = at_w2.drop(s2["employee_id"])
    assert 2.0 <= at_w2[s2["employee_id"]] / colleagues.median() <= 3.5


def test_only_the_fraudster_is_flagged_on_the_full_dataset(full, s2):
    """FR-51: the retuned check flags the right employee, and the evidence compares the
    product mix with colleagues'."""
    found = writeoff_check(full)
    assert list(found["employee_id"]) == [s2["employee_id"]]
    evidence = found.iloc[0]["evidence"]
    assert "times what colleagues at W2 write off for the same amount of work" in evidence
    assert "shoes or accessories, against" in evidence and "of colleagues'" in evidence
    assert found["anomaly_score"].notna().all()


@pytest.mark.parametrize("seed", [5, 6])
def test_no_honest_employee_is_flagged(seed):
    """Busy day-shift staff write off more honestly; the check allows for their workload.
    Seed 5 flagged an honest night-shift worker before the chance limit was tightened."""
    honest = generate(GeneratorConfig(seed=seed, plant_shrink=False))
    assert writeoff_check(honest).empty


def test_busy_people_are_judged_by_their_workload():
    """A hand-made warehouse: E1 handles 2.5 times the work of the others and writes off about
    2.5 times as much, which is honest. E4 does the same work as the others and writes off three
    times as much, which is not."""
    employees = pd.DataFrame(
        {
            "employee_id": ["E1", "E2", "E3", "E4", "E5"],
            "warehouse_id": "W1",
            "events_handled": [25_000, 10_000, 10_000, 10_000, 10_000],
        }
    )
    counts = {"E1": 38, "E2": 15, "E3": 15, "E4": 45, "E5": 15}
    events = pd.DataFrame(
        [
            {
                "event_type": "adjusted",
                "quantity": -1,
                "employee_id": employee,
                "warehouse_id": "W1",
                "product_id": "P001",
                "unit_price": 10.0,
                "event_time": pd.Timestamp("2025-03-01 15:00"),
            }
            for employee, n in counts.items()
            for _ in range(n)
        ]
    )
    found = employee_writeoffs(events, employees)
    assert list(found["employee_id"]) == ["E4"]
    assert found.iloc[0]["evidence"].startswith("45 write-offs, 3.0 times what colleagues")
    # Without workload, everyone counts as equally busy, and E1 would look suspicious too.
    plain = employee_writeoffs(events, employees.drop(columns="events_handled"))
    assert "E1" in set(plain["employee_id"])
