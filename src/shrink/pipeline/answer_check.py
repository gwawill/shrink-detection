"""Compare Gold's gaps with the shrink answer key (the T08 "done when" check).

Only two planted scenarios make the books disagree with the shelf:
- S1 night theft: stock vanishes, nothing is recorded.
- S4 bad receiving: more is recorded as received than really arrived.
(S2 and S3 change the books and the shelf together, so they leave no gap. Later detection steps
find them in other ways.)

So at every other warehouse and product, gaps must be only small counting noise. At S1 and S4
places, the gaps must add up to the planted losses, give or take that same noise.
"""

from collections.abc import Mapping

import pandas as pd

# The generator miscounts by at most 2 units, and a miscount shows up twice (once at the wrong
# count, and reversed at the next one). So noise can add up to at most 4 units for one product.
NOISE_TOLERANCE = 4


def planted_losses(answer_key: dict, event_time_of: Mapping[str, pd.Timestamp]) -> pd.DataFrame:
    """Every unit that should show up as a gap: warehouse_id, product_id, time, units.

    `event_time_of` gives the time of an event id (needed for S4, whose incidents are events).
    """
    scenarios = {s["scenario_id"]: s for s in answer_key["scenarios"]}
    rows = []
    s1 = scenarios["S1"]
    for incident in s1["incidents"]:
        rows.append(
            (
                s1["warehouse_id"],
                incident["product_id"],
                pd.Timestamp(incident["time"]),
                incident["units"],
            )
        )
    s4 = scenarios["S4"]
    for incident in s4["incidents"]:
        short = incident["units_recorded"] - incident["units_arrived"]
        when = pd.Timestamp(event_time_of[incident["event_id"]])
        rows.append((s4["warehouse_id"], incident["product_id"], when, short))
    return pd.DataFrame(rows, columns=["warehouse_id", "product_id", "time", "units"])


def check_gaps(position: pd.DataFrame, losses: pd.DataFrame) -> dict[str, bool]:
    """Return named pass/fail checks for a Gold daily-position table."""
    pair = ["warehouse_id", "product_id"]
    per_pair = position.groupby(pair).agg(
        total_gap=("gap_units", lambda s: int(s.fillna(0).sum())),
        biggest_daily_gap=("gap_units", lambda s: int(s.fillna(0).abs().max())),
        last_count_at=("last_count_at", "max"),
    )

    # Losses that happened after a product's last count are not visible yet.
    joined = losses.join(per_pair["last_count_at"], on=pair)
    visible = joined[joined["time"] < joined["last_count_at"]]
    expected = visible.groupby(pair)["units"].sum()

    shrink_pairs = per_pair.index.isin(losses.set_index(pair).index.unique())
    clean = per_pair[~shrink_pairs]
    planted = (
        per_pair[shrink_pairs].join(expected.rename("expected"), how="left").fillna({"expected": 0})
    )

    return {
        "gaps away from planted shrink are only small counting noise": bool(
            (clean["biggest_daily_gap"] <= NOISE_TOLERANCE).all()
            and (clean["total_gap"].abs() <= NOISE_TOLERANCE).all()
        ),
        "gaps at planted shrink add up to the answer key (within noise)": bool(
            ((planted["total_gap"] - planted["expected"]).abs() <= NOISE_TOLERANCE).all()
        ),
        "every planted theft and bad-receiving product has a positive gap": bool(
            (planted.loc[planted["expected"] > NOISE_TOLERANCE, "total_gap"] > 0).all()
        ),
    }


def visible_losses(position: pd.DataFrame, losses: pd.DataFrame) -> pd.Series:
    """Units lost per (warehouse, product) before that product's last count, i.e. the losses a
    count could have seen. Products with nothing visible are left out."""
    pair = ["warehouse_id", "product_id"]
    last_count = position.groupby(pair)["last_count_at"].max().rename("last_count_at")
    joined = losses.join(last_count, on=pair)
    visible = joined[joined["time"] < joined["last_count_at"]]
    per_pair = visible.groupby(pair)["units"].sum()
    return per_pair[per_pair > 0]


def score_findings(
    findings: pd.DataFrame, position: pd.DataFrame, losses: pd.DataFrame, answer_key: dict
) -> tuple[pd.DataFrame, dict]:
    """Score gap findings against the answer key (the T09 "done when" report).

    Returns a scoreboard with one row per gap-visible scenario (S1 and S4), and a summary with
    the number of findings and false alarms (findings where nothing was planted).
    """
    truth = visible_losses(position, losses)
    flagged = set(zip(findings["warehouse_id"], findings["product_id"], strict=True))
    scenario_of = {}
    for s in answer_key["scenarios"]:
        if s["scenario_id"] in ("S1", "S4"):
            for incident in s["incidents"]:
                scenario_of[(s["warehouse_id"], incident["product_id"])] = s

    rows = []
    for scenario_id in ("S1", "S4"):
        pairs = [p for p in truth.index if scenario_of[p]["scenario_id"] == scenario_id]
        found = [p for p in pairs if p in flagged]
        planted_units = int(sum(truth[p] for p in pairs))
        caught_units = int(sum(truth[p] for p in found))
        scenario = next(s for s in answer_key["scenarios"] if s["scenario_id"] == scenario_id)
        rows.append(
            {
                "scenario_id": scenario_id,
                "type": scenario["type"],
                "warehouse_id": scenario["warehouse_id"],
                "products_hit": len(pairs),
                "products_found": len(found),
                "units_lost": planted_units,
                "units_in_findings": caught_units,
                "share_of_units_found": round(caught_units / planted_units, 3)
                if planted_units
                else 0.0,
            }
        )

    false_alarms = len(flagged - set(truth.index))
    summary = {
        "findings": len(flagged),
        "false_alarms": false_alarms,
        "false_alarm_share": round(false_alarms / len(flagged), 3) if flagged else 0.0,
    }
    return pd.DataFrame(rows), summary
