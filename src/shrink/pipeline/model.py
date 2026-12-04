"""Train and judge the risk model (FR-9). No MLflow here, so it can be tested on the PC; the
notebook adds the MLflow tracking around these functions."""

import lightgbm as lgb
import numpy as np
import pandas as pd

from shrink.pipeline.features import FEATURES, RISING

TOP_K = 20  # the loss-prevention team can check about 20 places per period

# T71: a calm model. It learns from only a few snapshots with a few dozen "yes" rows each, so
# small trees, at least 50 rows behind every leaf, and no extra weight on the rare "yes" rows
# keep it from memorising luck. (Before T71: 200 trees of 15 leaves, 10 rows a leaf, balanced
# weights; with the quieter scenarios it ranked busy products that had never lost anything.)
MODEL_PARAMS = {
    "n_estimators": 100,
    "learning_rate": 0.05,
    "num_leaves": 7,
    "min_child_samples": 50,
    "random_state": 0,
    "n_jobs": 1,  # one thread, so the same data always gives the same model
    "verbose": -1,
}
# A monotone constraint: more shortfall so far can only raise a product's risk, never lower it.
# It stops the model drawing odd lessons from a handful of examples.
MONOTONE = [1 if name in RISING else 0 for name in FEATURES]


def time_split(table: pd.DataFrame, test_snapshots: int = 1):
    """Train on the earlier snapshots, test on the last one(s). Never mix them."""
    snapshots = sorted(table["snapshot_date"].unique())
    if len(snapshots) <= test_snapshots:
        raise ValueError("Not enough snapshots to keep some for testing.")
    cutoff = snapshots[-test_snapshots]
    return table[table["snapshot_date"] < cutoff], table[table["snapshot_date"] >= cutoff]


def train(train_rows: pd.DataFrame) -> lgb.LGBMClassifier:
    model = lgb.LGBMClassifier(**MODEL_PARAMS, monotone_constraints=MONOTONE)
    model.fit(train_rows[FEATURES], train_rows["label"])
    return model


def precision_at_k(scores, labels, k: int = TOP_K) -> float:
    """Of the k highest scores, the share that really were shrink."""
    order = np.argsort(-np.asarray(scores), kind="stable")[:k]
    return float(np.asarray(labels)[order].mean())


def simple_rule_scores(rows: pd.DataFrame) -> np.ndarray:
    """T36: the obvious rule a person would use without any model. Rank each product by the
    units it lost at counts in the last 30 days, and break ties with the last 90 days.

    The model is only worth having if it beats this. Dividing the 90-day units by 1,000 keeps
    them smaller than one 30-day unit, so they only decide between products that are equal on
    the last 30 days."""
    return (rows["short_units_30d"] + rows["short_units_90d"] / 1000).to_numpy(dtype=float)


def evaluate(model, test_rows: pd.DataFrame, k: int = TOP_K) -> dict:
    """Precision at top k for each test snapshot (averaged), for the model, for the simple rule
    "what lost stock last month" (T36), and for picking k at random."""
    results = []
    for _, rows in test_rows.groupby("snapshot_date"):
        scores = model.predict_proba(rows[FEATURES])[:, 1]
        results.append(
            (
                precision_at_k(scores, rows["label"], k),
                precision_at_k(simple_rule_scores(rows), rows["label"], k),
                rows["label"].mean(),
            )
        )
    precision, simple_rule, baseline = np.mean(results, axis=0)
    return {
        "precision_at_top_k": round(float(precision), 3),
        "simple_rule_precision": round(float(simple_rule), 3),
        "random_baseline": round(float(baseline), 3),
        "lift": round(float(precision / baseline), 1) if baseline else float("inf"),
        "test_rows": len(test_rows),
        "test_positives": int(test_rows["label"].sum()),
    }


def risk_scores(model, rows: pd.DataFrame) -> pd.DataFrame:
    """Score every warehouse and product, riskiest first, with a 1-based rank."""
    scored = rows[["warehouse_id", "product_id", "snapshot_date"]].copy()
    scored["risk_score"] = model.predict_proba(rows[FEATURES])[:, 1].round(4)
    scored = scored.sort_values(
        ["risk_score", "warehouse_id", "product_id"], ascending=[False, True, True]
    )
    scored["risk_rank"] = range(1, len(scored) + 1)
    return scored.reset_index(drop=True)


def replaces_champion(
    new_score: float, champion_score: float | None, champion_features: str | None
) -> tuple[bool, str]:
    """Should the new model become the champion? Returns (yes or no, the reason in words).

    Scores are only comparable between models that use the same features: a champion trained on
    other features (such as before T71 dropped `unit_price`) cannot even score today's rows, and
    its score was measured on other data. So a different feature list means the new model wins.
    `champion_features` is the champion run's `features` parameter, comma-separated.
    """
    if champion_score is None:
        return True, "there is no champion yet"
    if champion_features != ",".join(FEATURES):
        return True, "the champion uses a different feature list, so the scores do not compare"
    if new_score >= champion_score:
        return True, f"it scores at least as well ({new_score:.2f} against {champion_score:.2f})"
    return False, f"the champion scores better ({champion_score:.2f} against {new_score:.2f})"
