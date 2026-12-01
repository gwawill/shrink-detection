"""How is stock being lost? Four pattern checks, and one combined findings table (FR-8).

| Pattern              | What it looks for                                                  |
|----------------------|--------------------------------------------------------------------|
| expensive_products   | a warehouse's losses are concentrated on its most expensive items |
| employee_writeoffs   | one employee writes off stock far more often than colleagues       |
| transfer_mismatch    | transfers on one route arrive with fewer units than were sent      |
| one_dock             | counts come up short after deliveries at one particular dock       |

Each pattern becomes a finding of its own (at warehouse, employee, route or dock level). The
product-level gap findings from T09 are then labelled with the pattern that explains them.

The thresholds sit far from what honest data produces (see the T10 notes in the report), so they
do not depend on knowing the answer key.
"""

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from shrink.shared.position import business_day

# expensive_products
EXPENSIVE_PRICE_QUANTILE = 0.9  # "expensive" = the top 10% of products by price
EXPENSIVE_MIN_FINDINGS = 3  # at least this many expensive products flagged in the warehouse...
EXPENSIVE_MIN_SHARE = 0.7  # ...and together they make up at least 70% of its flagged value

# employee_writeoffs
WRITEOFF_MIN_RATIO = 3.0  # at least 3 times the median of colleagues at the same warehouse
WRITEOFF_MIN_COUNT = 20  # and at least 20 write-offs, so a quiet warehouse cannot trigger it

# transfer_mismatch
TRANSFER_MIN_SHORT = 3  # at least 3 transfers on the route arrived short

# one_dock
DOCK_MIN_INTERVALS = 30  # enough count intervals with a delivery at the dock to judge
DOCK_MIN_RATE_RATIO = 3.0  # short counts at least 3 times as often as without that dock
DOCK_MIN_EXTRA_SHORT = 0.25  # and at least 0.25 more units short per count, on average

ALL_FINDING_COLUMNS = [
    "finding_id",
    "level",
    "pattern",
    "warehouse_id",
    "product_id",
    "employee_id",
    "dock_id",
    "to_warehouse_id",
    "rules",
    "first_date",
    "last_date",
    "events",
    "units",
    "value",
    "anomaly_score",
    "evidence",
]

ALL_FINDINGS_SCHEMA = (
    "finding_id string, level string, pattern string, warehouse_id string, product_id string, "
    "employee_id string, dock_id string, to_warehouse_id string, rules string, "
    "first_date date, last_date date, events long, units long, value double, "
    "anomaly_score double, evidence string"
)


def _finding(**values) -> dict:
    return {column: values.get(column) for column in ALL_FINDING_COLUMNS}


# ---- expensive_products ------------------------------------------------------------------


def expensive_products(gap_findings: pd.DataFrame, products: pd.DataFrame):
    """Return (findings, expensive product ids)."""
    cutoff = products["unit_price"].quantile(EXPENSIVE_PRICE_QUANTILE)
    expensive = set(products.loc[products["unit_price"] >= cutoff, "product_id"])
    rows = []
    for warehouse_id, group in gap_findings.groupby("warehouse_id"):
        on_expensive = group[group["product_id"].isin(expensive)]
        share = on_expensive["gap_value"].sum() / group["gap_value"].sum()
        if len(on_expensive) >= EXPENSIVE_MIN_FINDINGS and share >= EXPENSIVE_MIN_SHARE:
            rows.append(
                _finding(
                    finding_id=f"P-{warehouse_id}-expensive",
                    level="warehouse",
                    pattern="expensive_products",
                    warehouse_id=warehouse_id,
                    first_date=on_expensive["first_short_date"].min(),
                    last_date=on_expensive["last_short_date"].max(),
                    events=int(on_expensive["short_counts"].sum()),
                    units=int(on_expensive["gap_units"].sum()),
                    value=round(float(on_expensive["gap_value"].sum()), 2),
                    evidence=f"{len(on_expensive)} of the warehouse's most expensive products "
                    f"are short, making up {share:.0%} of its flagged losses",
                )
            )
    return pd.DataFrame(rows, columns=ALL_FINDING_COLUMNS), expensive


# ---- employee_writeoffs ------------------------------------------------------------------


def employee_writeoffs(events: pd.DataFrame, employees: pd.DataFrame) -> pd.DataFrame:
    """Flag employees who write off stock far more often than their colleagues.

    An Isolation Forest scores how unusual each employee's write-off behaviour is across several
    measures at once; the rule then keeps only unusual employees whose write-offs are also far
    above their colleagues' median.
    """
    writeoffs = events[(events["event_type"] == "adjusted") & (events["quantity"] < 0)]
    stats = employees[["employee_id", "warehouse_id"]].merge(
        writeoffs.groupby("employee_id").agg(
            writeoffs=("quantity", "size"),
            units=("quantity", lambda s: int(-s.sum())),
            avg_price=("unit_price", "mean"),
            first_date=("event_time", "min"),
            last_date=("event_time", "max"),
        ),
        on="employee_id",
        how="left",
    )
    # Dollar value written off by each employee.
    written_off = -writeoffs["quantity"] * writeoffs["unit_price"]
    values = written_off.groupby(writeoffs["employee_id"]).sum()
    stats["value"] = stats["employee_id"].map(values).fillna(0.0)
    stats[["writeoffs", "units"]] = stats[["writeoffs", "units"]].fillna(0).astype(int)
    stats["avg_price"] = stats["avg_price"].fillna(0.0)
    peer_median = stats.groupby("warehouse_id")["writeoffs"].transform("median")
    stats["ratio_to_peers"] = stats["writeoffs"] / peer_median.clip(lower=1)

    features = stats[["writeoffs", "units", "avg_price", "ratio_to_peers"]].to_numpy(float)
    forest = IsolationForest(n_estimators=200, random_state=0).fit(features)
    stats["anomaly_score"] = -forest.score_samples(features)  # higher = more unusual
    stats["unusual"] = forest.predict(features) == -1

    flagged = stats[
        stats["unusual"]
        & (stats["ratio_to_peers"] >= WRITEOFF_MIN_RATIO)
        & (stats["writeoffs"] >= WRITEOFF_MIN_COUNT)
    ]
    rows = [
        _finding(
            finding_id=f"P-{row.employee_id}-writeoffs",
            level="employee",
            pattern="employee_writeoffs",
            warehouse_id=row.warehouse_id,
            employee_id=row.employee_id,
            first_date=business_day(row.first_date),
            last_date=business_day(row.last_date),
            events=int(row.writeoffs),
            units=int(row.units),
            value=round(float(row.value), 2),
            anomaly_score=round(float(row.anomaly_score), 3),
            evidence=f"{row.writeoffs} write-offs, {row.ratio_to_peers:.1f} times the median of "
            f"colleagues at {row.warehouse_id}",
        )
        for row in flagged.itertuples(index=False)
    ]
    return pd.DataFrame(rows, columns=ALL_FINDING_COLUMNS)


# ---- transfer_mismatch -------------------------------------------------------------------


def transfer_mismatches(events: pd.DataFrame) -> pd.DataFrame:
    """Flag routes where transfers arrive with fewer units than were sent."""
    columns = ["transfer_id", "warehouse_id", "product_id", "quantity", "event_time", "unit_price"]
    sent = events.loc[events["event_type"] == "transferred_out", columns]
    arrived = events.loc[events["event_type"] == "transferred_in", columns]
    legs = sent.merge(arrived, on="transfer_id", suffixes=("_out", "_in"))
    legs["short"] = legs["quantity_out"] - legs["quantity_in"]
    short = legs[legs["short"] > 0]

    rows = []
    for (origin, destination), group in short.groupby(["warehouse_id_out", "warehouse_id_in"]):
        if len(group) < TRANSFER_MIN_SHORT:
            continue
        on_route = legs[
            (legs["warehouse_id_out"] == origin) & (legs["warehouse_id_in"] == destination)
        ]
        rows.append(
            _finding(
                finding_id=f"P-{origin}-{destination}-transfers",
                level="route",
                pattern="transfer_mismatch",
                warehouse_id=origin,
                to_warehouse_id=destination,
                first_date=business_day(group["event_time_out"].min()),
                last_date=business_day(group["event_time_out"].max()),
                events=len(group),
                units=int(group["short"].sum()),
                value=round(float((group["short"] * group["unit_price_out"]).sum()), 2),
                evidence=f"{len(group)} of {len(on_route)} transfers from {origin} to "
                f"{destination} arrived short",
            )
        )
    return pd.DataFrame(rows, columns=ALL_FINDING_COLUMNS)


# ---- one_dock ----------------------------------------------------------------------------


def count_intervals(events: pd.DataFrame, position: pd.DataFrame) -> pd.DataFrame:
    """One row per count after the first: the time since the previous count, its gap, and the
    docks that received deliveries of that product in between."""
    pair = ["warehouse_id", "product_id"]
    counts = events.loc[
        events["event_type"] == "counted", [*pair, "event_time", "unit_price"]
    ].sort_values("event_time", kind="stable")
    counts["previous"] = counts.groupby(pair)["event_time"].shift()
    counts = counts.dropna(subset=["previous"]).reset_index(drop=True)
    counts["interval"] = counts.index
    counts["date"] = counts["event_time"].map(business_day)
    gaps = position.dropna(subset=["gap_units"])[[*pair, "date", "gap_units"]]
    counts = counts.merge(gaps, on=[*pair, "date"], how="left")
    counts["short"] = counts["gap_units"].fillna(0).clip(lower=0).astype(int)

    # Match each delivery to the first count after it (for the same warehouse and product).
    receipts = events.loc[events["event_type"] == "received", [*pair, "event_time", "dock_id"]]
    matched = pd.merge_asof(
        receipts.sort_values("event_time"),
        counts[[*pair, "event_time", "interval"]].sort_values("event_time"),
        on="event_time",
        by=pair,
        direction="forward",
        allow_exact_matches=False,
    ).dropna(subset=["interval"])
    docks = matched.groupby("interval")["dock_id"].agg(lambda s: frozenset(s))
    counts["docks"] = (
        counts["interval"]
        .map(docks)
        .apply(lambda value: value if isinstance(value, frozenset) else frozenset())
    )
    return counts


def bad_docks(intervals: pd.DataFrame):
    """Return (findings, set of (warehouse, product) whose short counts followed a delivery at a
    flagged dock)."""
    rows, explained = [], set()
    for warehouse_id, group in intervals.groupby("warehouse_id"):
        for dock_id in sorted(set().union(*group["docks"])):
            has = group["docks"].map(lambda docks, d=dock_id: d in docks)
            with_dock, without = group[has], group[~has]
            if len(with_dock) < DOCK_MIN_INTERVALS or without.empty:
                continue
            rate_with = (with_dock["short"] > 0).mean()
            rate_without = (without["short"] > 0).mean()
            extra = with_dock["short"].mean() - without["short"].mean()
            if rate_with < DOCK_MIN_RATE_RATIO * max(rate_without, 1e-9):
                continue
            if extra < DOCK_MIN_EXTRA_SHORT:
                continue
            short = with_dock[with_dock["short"] > 0]
            explained |= set(zip(short["warehouse_id"], short["product_id"], strict=True))
            rows.append(
                _finding(
                    finding_id=f"P-{dock_id}-receiving",
                    level="dock",
                    pattern="one_dock",
                    warehouse_id=warehouse_id,
                    dock_id=dock_id,
                    first_date=short["date"].min(),
                    last_date=short["date"].max(),
                    events=len(short),
                    units=int(short["short"].sum()),
                    value=round(float((short["short"] * short["unit_price"]).sum()), 2),
                    evidence=f"counts after a delivery at {dock_id} came up short "
                    f"{rate_with:.0%} of the time, against {rate_without:.0%} otherwise",
                )
            )
    return pd.DataFrame(rows, columns=ALL_FINDING_COLUMNS), explained


# ---- everything together -----------------------------------------------------------------


def build_findings(
    gap_findings: pd.DataFrame,
    events: pd.DataFrame,
    position: pd.DataFrame,
    products: pd.DataFrame,
    employees: pd.DataFrame,
) -> pd.DataFrame:
    """All findings in one table: the four pattern checks, plus the T09 product findings
    labelled with the pattern that explains them ("unexplained" if none does).

    `events` needs the adjusted, transferred_out, transferred_in, received and counted events,
    with unit_price joined in.
    """
    expensive_found, expensive = expensive_products(gap_findings, products)
    docks_found, dock_explained = bad_docks(count_intervals(events, position))
    patterns = [
        expensive_found,
        employee_writeoffs(events, employees),
        transfer_mismatches(events),
        docks_found,
    ]

    expensive_warehouses = set(expensive_found["warehouse_id"])
    labels = []
    for row in gap_findings.itertuples(index=False):
        if row.warehouse_id in expensive_warehouses and row.product_id in expensive:
            labels.append("expensive_products")
        elif (row.warehouse_id, row.product_id) in dock_explained:
            labels.append("one_dock")
        else:
            labels.append("unexplained")
    products_found = pd.DataFrame(
        {
            "finding_id": gap_findings["finding_id"],
            "level": "product",
            "pattern": labels,
            "warehouse_id": gap_findings["warehouse_id"],
            "product_id": gap_findings["product_id"],
            "rules": gap_findings["rules"],
            "first_date": gap_findings["first_short_date"],
            "last_date": gap_findings["last_short_date"],
            "events": gap_findings["short_counts"],
            "units": gap_findings["gap_units"],
            "value": gap_findings["gap_value"],
            "evidence": [
                f"{n} short counts, {u} units in total, biggest single gap {b}"
                for n, u, b in zip(
                    gap_findings["short_counts"],
                    gap_findings["gap_units"],
                    gap_findings["biggest_gap"],
                    strict=True,
                )
            ],
        },
        columns=ALL_FINDING_COLUMNS,
    )

    found = pd.concat([*patterns, products_found], ignore_index=True)
    level_order = {"warehouse": 0, "employee": 1, "route": 2, "dock": 3, "product": 4}
    found["_order"] = found["level"].map(level_order)
    found = found.sort_values(["_order", "value", "finding_id"], ascending=[True, False, True])
    found = found.drop(columns="_order").reset_index(drop=True)
    found["events"] = found["events"].astype("Int64")
    found["units"] = found["units"].astype("Int64")
    found["value"] = found["value"].astype(float)
    found["anomaly_score"] = found["anomaly_score"].astype(float)
    return found[ALL_FINDING_COLUMNS]


def hidden_found_as_unexplained(findings: pd.DataFrame, answer_key: dict, true_products: set):
    """For the secret scenario (T30): (products with a visible S5 loss, how many of them have an
    "unexplained" product finding). The discovery agent starts from exactly these findings.

    Once a manager adopts a rule that catches them (T41), they are `discovered` instead, which
    counts as found too (SC-20)."""
    s5 = next((s for s in answer_key["scenarios"] if s["scenario_id"] == "S5"), None)
    if s5 is None:
        return 0, 0
    hit = {pair for pair in true_products if pair[0] == s5["warehouse_id"]}
    hit &= {(s5["warehouse_id"], product) for product in s5["product_ids"]}
    unexplained = findings[
        (findings["level"] == "product") & findings["pattern"].isin(["unexplained", "discovered"])
    ]
    found = hit & set(zip(unexplained["warehouse_id"], unexplained["product_id"], strict=True))
    return len(hit), len(found)


def scenario_matches(findings: pd.DataFrame, answer_key: dict) -> dict[str, bool]:
    """For each scenario: is there a pattern finding with the right label at the right place?"""
    s = {scenario["scenario_id"]: scenario for scenario in answer_key["scenarios"]}
    pattern = findings[findings["level"] != "product"]

    def has(**match) -> bool:
        mask = np.ones(len(pattern), dtype=bool)
        for column, value in match.items():
            mask &= (pattern[column] == value).to_numpy()
        return bool(mask.any())

    return {
        "S1": has(pattern="expensive_products", warehouse_id=s["S1"]["warehouse_id"]),
        "S2": has(pattern="employee_writeoffs", employee_id=s["S2"]["employee_id"]),
        "S3": has(
            pattern="transfer_mismatch",
            warehouse_id=s["S3"]["from_warehouse_id"],
            to_warehouse_id=s["S3"]["to_warehouse_id"],
        ),
        "S4": has(pattern="one_dock", dock_id=s["S4"]["dock_id"]),
    }


def false_alarms(findings: pd.DataFrame, answer_key: dict, true_products: set) -> pd.DataFrame:
    """Findings that match nothing that was planted.

    `true_products` is the set of (warehouse, product) with visible planted losses (from
    `answer_check.visible_losses`).
    """
    s = {scenario["scenario_id"]: scenario for scenario in answer_key["scenarios"]}
    expected_labels = {
        s["S1"]["warehouse_id"]: {"expensive_products"},
        s["S4"]["warehouse_id"]: {"one_dock"},
    }
    if "S5" in s:
        # The secret scenario (T30): no built-in rule knows it, so its products are rightly
        # "unexplained", or "discovered" once a manager adopts a rule that catches them (T41).
        expected_labels[s["S5"]["warehouse_id"]] = {"unexplained", "discovered"}

    # S6, background theft (T64): no pattern explains it, so its products are rightly
    # "unexplained" (or "discovered", if an adopted rule happens to catch them), anywhere.
    background = {
        (incident["warehouse_id"], incident["product_id"])
        for incident in s.get("S6", {}).get("incidents", [])
    }

    def product_is_true(row) -> bool:
        pair = (row.warehouse_id, row.product_id)
        if pair not in true_products:
            return False
        if row.pattern in expected_labels.get(row.warehouse_id, set()):
            return True
        return pair in background and row.pattern in {"unexplained", "discovered"}

    # An adopted rule's own finding (T41) is right when at least one loss it explained is a
    # real planted one.
    explained = findings[(findings["level"] == "product") & (findings["pattern"] == "discovered")]
    good_rules = {
        label.strip()
        for row in explained.itertuples()
        if product_is_true(row)
        for label in (row.rules or "").split(";")
        if label.strip().startswith("rule ")
    }

    def is_true(row) -> bool:
        if row.level == "product":
            return product_is_true(row)
        if row.level == "rule":
            return row.rules in good_rules
        if row.pattern == "expensive_products":
            return row.warehouse_id == s["S1"]["warehouse_id"]
        if row.pattern == "employee_writeoffs":
            return row.employee_id == s["S2"]["employee_id"]
        if row.pattern == "transfer_mismatch":
            return (row.warehouse_id, row.to_warehouse_id) == (
                s["S3"]["from_warehouse_id"],
                s["S3"]["to_warehouse_id"],
            )
        if row.pattern == "one_dock":
            return row.dock_id == s["S4"]["dock_id"]
        return False

    mask = [not is_true(row) for row in findings.itertuples(index=False)]
    return findings[mask]
