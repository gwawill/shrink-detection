"""Tests for the risk model's features, split, measure and quality (T11: FR-9, SC-3)."""

from datetime import timedelta

import numpy as np
import pandas as pd
import pytest
from positions import positions_for

from shrink.pipeline.features import (
    FEATURES,
    HORIZON_DAYS,
    features_at,
    labels_after,
    snapshot_dates,
    training_table,
)
from shrink.pipeline.model import (
    TOP_K,
    evaluate,
    precision_at_k,
    risk_scores,
    simple_rule_scores,
    time_split,
    train,
)


# The full dataset (T71). With the quieter S1 and S2 (T67, T68), a small world's test month
# holds only a handful of products that come up short, too few to judge a top 20 fairly. The
# full dataset has 20 to 30, like the data 05_risk_model really runs on.
@pytest.fixture(scope="module")
def position(full):
    return positions_for(full)


@pytest.fixture(scope="module")
def table(position):
    return training_table(position)


def test_snapshots_leave_room_for_a_full_label_window(position):
    snapshots = snapshot_dates(position)
    assert len(snapshots) >= 3
    assert all(day + timedelta(days=HORIZON_DAYS) <= position["date"].max() for day in snapshots)


def test_features_never_see_the_future(position):
    """Changing everything after the snapshot must not change the snapshot's features."""
    snapshot = snapshot_dates(position)[1]
    before = features_at(position, snapshot)

    changed = position.copy()
    future = changed["date"] > snapshot
    changed.loc[future, "gap_units"] = 99
    changed.loc[future, "sold"] = 999
    changed.loc[future, "adjusted"] = -50
    after = features_at(changed, snapshot)

    pd.testing.assert_frame_equal(before, after)


def test_labels_only_use_the_future():
    position = pd.DataFrame(
        {
            "warehouse_id": "W1",
            "product_id": ["P1"] * 4 + ["P2"] * 4,
            "date": [pd.Timestamp(f"2025-01-{d:02d}").date() for d in (1, 5, 10, 20)] * 2,
            "gap_units": pd.array([50, None, 2, 2, None, None, 1, None], dtype="Int64"),
        }
    )
    labels = labels_after(position, pd.Timestamp("2025-01-01").date())
    # P1: the 50 is on the snapshot day itself (the past); 2 + 2 later reaches 3. P2: only 1.
    assert labels.to_dict() == {("W1", "P1"): 1, ("W1", "P2"): 0}


def test_time_split_keeps_test_after_train(table):
    train_rows, test_rows = time_split(table)
    assert train_rows["snapshot_date"].max() < test_rows["snapshot_date"].min()
    assert len(train_rows) + len(test_rows) == len(table)


def test_precision_at_k():
    scores = [0.9, 0.8, 0.7, 0.1]
    labels = [1, 0, 1, 1]
    assert precision_at_k(scores, labels, k=2) == 0.5
    assert precision_at_k(scores, labels, k=3) == pytest.approx(2 / 3)


def test_simple_rule_ranks_by_last_month_then_last_three_months():
    rows = pd.DataFrame(
        {
            "short_units_30d": [0, 5, 5, 2],
            "short_units_90d": [40, 5, 9, 2],
        }
    )
    # 30 days first (5, 5, 2, 0); the tie between the two 5s goes to the bigger 90-day loss.
    assert list(np.argsort(-simple_rule_scores(rows), kind="stable")) == [2, 1, 3, 0]


def test_evaluate_reports_the_simple_rule_next_to_the_model(table):
    """T36: both numbers on the same test days. No assumption about which one wins."""
    train_rows, test_rows = time_split(table)
    result = evaluate(train(train_rows), test_rows)
    assert 0 <= result["simple_rule_precision"] <= 1
    expected = precision_at_k(simple_rule_scores(test_rows), test_rows["label"])
    assert result["simple_rule_precision"] == pytest.approx(expected, abs=0.001)


def test_model_clearly_beats_random_guessing(table):
    """SC-3: the riskiest 20 contain clearly more real shrink than a random 20 would."""
    train_rows, test_rows = time_split(table)
    result = evaluate(train(train_rows), test_rows)
    assert result["test_positives"] > 0
    assert result["precision_at_top_k"] >= 3 * result["random_baseline"], result


def test_same_data_gives_the_same_model(table):
    train_rows, test_rows = time_split(table)
    first = train(train_rows).predict_proba(test_rows[FEATURES])
    second = train(train_rows).predict_proba(test_rows[FEATURES])
    assert (first == second).all()


def test_risk_scores_are_ranked(table, position):
    model = train(time_split(table)[0])
    scored = risk_scores(model, features_at(position, position["date"].max()))
    assert scored["risk_rank"].tolist() == list(range(1, len(scored) + 1))
    assert scored["risk_score"].is_monotonic_decreasing
    assert scored["risk_score"].between(0, 1).all()
    assert len(scored) > TOP_K


def test_more_shortfall_never_lowers_the_risk(table):
    """T71: the monotone constraint. Adding units short in the last 30 days (and so in the last
    90) can only raise a product's score."""
    train_rows, test_rows = time_split(table)
    model = train(train_rows)
    worse = test_rows.copy()
    worse["short_units_30d"] += 5
    worse["short_units_90d"] += 5
    before = model.predict_proba(test_rows[FEATURES])[:, 1]
    after = model.predict_proba(worse[FEATURES])[:, 1]
    assert (after >= before - 1e-12).all()
    assert (after > before).any()


def test_a_champion_with_other_features_is_always_replaced():
    """T71 dropped `unit_price`: an older champion cannot score today's rows, and its score was
    measured on other data, so the new model wins whatever the scores say."""
    from shrink.pipeline.model import replaces_champion

    same = ",".join(FEATURES)
    assert replaces_champion(0.2, None, None)[0]
    assert replaces_champion(0.2, 0.8, "unit_price," + same) == (
        True,
        "the champion uses a different feature list, so the scores do not compare",
    )
    assert replaces_champion(0.3, 0.3, same)[0]
    assert not replaces_champion(0.2, 0.3, same)[0]
