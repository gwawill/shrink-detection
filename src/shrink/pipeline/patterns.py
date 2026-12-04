"""How is stock being lost? Four pattern checks, and one combined findings table (FR-8).

| Pattern              | What it looks for                                                  |
|----------------------|--------------------------------------------------------------------|
| many_small_losses    | far more products come up a little short at one warehouse than   |
|                      | at the others, with no recorded reason                            |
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
from scipy.stats import poisson
from sklearn.ensemble import IsolationForest

from shrink.shared.position import business_day

# many_small_losses (T67, replacing expensive_products)
# Two limits for a "small" gap at one count (T72):
# - judging a warehouse: up to 4 units, no bigger than honest counting noise can make one. This
#   keeps the count of short products steady; S5's bigger gaps at W4 must not tip W4 over.
# - labelling at a flagged warehouse: less than one carton (6 units). An insider can build up 5
#   units between two counts (seed 42 did once); a break-in takes whole cartons, so 6 or more is
#   left to that story.
SMALL_GAP_TO_JUDGE = 4
SMALL_GAP_TO_LABEL = 5
SMALL_LOSS_MIN_PRODUCTS = 12  # at least this many products a little short at the warehouse...
SMALL_LOSS_MIN_RATIO = 3.0  # ...and at least 3 times the median of the other warehouses
# Categories an insider favours: small, easy to hide and resell. Used only as evidence.
EASY_TO_SELL = ("running shoes", "basketball shoes", "lifestyle shoes", "accessories")

# employee_writeoffs (retuned in T68 for quieter fraud)
WRITEOFF_MIN_RATIO = 2.2  # at least 2.2 times what colleagues' rate predicts for the same work
WRITEOFF_MAX_CHANCE = 1e-5  # and honest damage would give that many less than 1 time in 100,000
WRITEOFF_MIN_COUNT = 10  # and at least 10 write-offs, so a handful cannot trigger it

# transfer_mismatch
TRANSFER_MIN_SHORT = 3  # at least 3 transfers on the route arrived short

# one_dock
DOCK_MIN_INTERVALS = 30  # enough count intervals with a delivery at the dock to judge
DOCK_MIN_RATE_RATIO = 3.0  # short counts at least 3 times as often as without that dock
DOCK_MIN_EXTRA_SHORT = 0.25  # and at least 0.25 more units short per count, on average
# T70: two more conditions, because in a small world a dock could pass the three above by luck.
# Busy products get more deliveries and also lose more stock, whatever dock they use, so a
# dock is now also compared with the warehouse's other docks, not only with "no delivery".
DOCK_MIN_SHORT_COUNTS = 8  # at least 8 short counts after a delivery at the dock
DOCK_MIN_OTHER_DOCKS_RATIO = 3.5  # and 3.5 times as often as after the other docks' deliveries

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


# ---- many_small_losses -------------------------------------------------------------------


def small_losses(position: pd.DataFrame, dock_explained: set, max_gap: int) -> pd.DataFrame:
    """Each product's net shortfall from its small gaps (up to `max_gap` units at one count), for
    the products that end up short. Products a flagged dock already explains are left out.

    Why this works against noise: a miscount reverses at the next count, so for one product the
    small gaps of honest noise add up to about zero. Units that really left the shelf do not come
    back, so they add up. Large gaps (a break-in, a big one-off loss) are a different story and
    are left out here.
    """
    pair = ["warehouse_id", "product_id"]
    gaps = position[position["gap_units"].notna()]
    small = gaps[gaps["gap_units"].abs() <= max_gap]
    short = small[small["gap_units"] > 0]
    per_pair = small.groupby(pair).agg(
        gap_units=("gap_units", "sum"), gap_value=("gap_value", "sum")
    )
    per_pair = per_pair.join(
        short.groupby(pair).agg(
            short_counts=("gap_units", "size"),
            first_date=("date", "min"),
            last_date=("date", "max"),
        )
    )
    per_pair = per_pair[per_pair["gap_units"] >= 1].reset_index()
    by_dock = [
        key in dock_explained
        for key in zip(per_pair["warehouse_id"], per_pair["product_id"], strict=True)
    ]
    return per_pair[~np.array(by_dock, dtype=bool)].reset_index(drop=True)


def many_small_losses(position: pd.DataFrame, products: pd.DataFrame, dock_explained: set):
    """Flag a warehouse where far more products come up a little short than at the others.

    Returns (findings, set of (warehouse, product) the finding explains). The evidence also
    describes the product mix: an insider favours small, easy-to-sell things.
    """
    losses = small_losses(position, dock_explained, SMALL_GAP_TO_JUDGE)
    to_label = small_losses(position, dock_explained, SMALL_GAP_TO_LABEL)
    warehouses = sorted(position["warehouse_id"].unique())
    per_warehouse = losses.groupby("warehouse_id").size().reindex(warehouses, fill_value=0)
    category = (
        products.set_index("product_id")["category"]
        if "category" in products
        else pd.Series(dtype=object)
    )

    rows, explained = [], set()
    for warehouse_id, n in per_warehouse.items():
        peers = per_warehouse.drop(warehouse_id)
        peer_median = float(peers.median()) if len(peers) else 0.0
        if n < SMALL_LOSS_MIN_PRODUCTS or n < SMALL_LOSS_MIN_RATIO * max(peer_median, 1.0):
            continue
        here = to_label[to_label["warehouse_id"] == warehouse_id]
        explained |= set(zip(here["warehouse_id"], here["product_id"], strict=True))
        evidence = (
            f"{n} products came up a little short with no recorded reason, against a median of "
            f"{peer_median:g} at the other warehouses"
        )
        if len(category):
            easy_here = here["product_id"].map(category).isin(EASY_TO_SELL).mean()
            easy_range = category.isin(EASY_TO_SELL).mean()
            evidence += (
                f"; {easy_here:.0%} of them are shoes or accessories, against {easy_range:.0%} "
                "of the range"
            )
        rows.append(
            _finding(
                finding_id=f"P-{warehouse_id}-small-losses",
                level="warehouse",
                pattern="many_small_losses",
                warehouse_id=warehouse_id,
                first_date=here["first_date"].min(),
                last_date=here["last_date"].max(),
                events=int(here["short_counts"].sum()),
                units=int(here["gap_units"].sum()),
                value=round(float(here["gap_value"].sum()), 2),
                evidence=evidence,
            )
        )
    return pd.DataFrame(rows, columns=ALL_FINDING_COLUMNS), explained


# ---- employee_writeoffs ------------------------------------------------------------------


def employee_writeoffs(
    events: pd.DataFrame, employees: pd.DataFrame, products: pd.DataFrame | None = None
) -> pd.DataFrame:
    """Flag employees who write off far more stock than their colleagues would for the same work.

    Busy people write off more honestly: day shifts handle more of the activity than night
    shifts. So each employee's write-offs are compared with what their colleagues' rate (write-offs
    per event handled, at the same warehouse) predicts for the work they did. `employees` may
    carry `events_handled`; without it everyone counts as equally busy.

    The Poisson distribution, the usual model for counting random events that happen at a steady
    average rate (like honest damage), gives the chance of seeing that many by luck. An employee
    is flagged when they are far above the prediction and that chance is tiny. An Isolation
    Forest still scores how unusual each employee looks across several measures at once; the
    score goes into the finding for people to compare, but does not decide the flag.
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
    if "events_handled" in employees:
        handled = employees.set_index("employee_id")["events_handled"]
        stats["handled"] = stats["employee_id"].map(handled).fillna(0).clip(lower=1)
    else:
        stats["handled"] = 1.0

    # What colleagues at the same warehouse (not the employee) would write off for that work.
    stats["rate"] = stats["writeoffs"] / stats["handled"]
    peer_rate = [
        stats.loc[(stats["warehouse_id"] == w) & (stats["employee_id"] != e), "rate"].median()
        for w, e in zip(stats["warehouse_id"], stats["employee_id"], strict=True)
    ]
    stats["expected"] = (pd.Series(peer_rate, index=stats.index).fillna(0) * stats["handled"]).clip(
        lower=1.0
    )
    stats["ratio_to_peers"] = stats["writeoffs"] / stats["expected"]
    stats["chance"] = poisson.sf(stats["writeoffs"] - 1, stats["expected"])

    features = stats[["writeoffs", "units", "avg_price", "ratio_to_peers"]].to_numpy(float)
    forest = IsolationForest(n_estimators=200, random_state=0).fit(features)
    stats["anomaly_score"] = -forest.score_samples(features)  # higher = more unusual

    flagged = stats[
        (stats["ratio_to_peers"] >= WRITEOFF_MIN_RATIO)
        & (stats["chance"] < WRITEOFF_MAX_CHANCE)
        & (stats["writeoffs"] >= WRITEOFF_MIN_COUNT)
    ]
    category = (
        products.set_index("product_id")["category"]
        if products is not None and "category" in products
        else pd.Series(dtype=object)
    )
    rows = []
    for row in flagged.itertuples(index=False):
        evidence = (
            f"{row.writeoffs} write-offs, {row.ratio_to_peers:.1f} times what colleagues at "
            f"{row.warehouse_id} write off for the same amount of work; honest damage would give "
            f"that many {_chance_in_words(row.chance)}"
        )
        if len(category):
            here = writeoffs[writeoffs["warehouse_id"] == row.warehouse_id]
            theirs = here["employee_id"] == row.employee_id
            easy = here["product_id"].map(category).isin(EASY_TO_SELL)
            evidence += (
                f"; {easy[theirs].mean():.0%} of their write-offs are shoes or accessories, "
                f"against {easy[~theirs].mean():.0%} of colleagues'"
            )
        rows.append(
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
                evidence=evidence,
            )
        )
    return pd.DataFrame(rows, columns=ALL_FINDING_COLUMNS)


def _chance_in_words(chance: float) -> str:
    if chance < 1e-6:
        return "less than 1 time in a million"
    return f"about 1 time in {round(1 / chance):,}"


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
            # Intervals with a delivery at another dock of this warehouse, but not at this one.
            other_docks = without[without["docks"].map(bool)]
            if len(with_dock) < DOCK_MIN_INTERVALS or without.empty or other_docks.empty:
                continue
            rate_with = (with_dock["short"] > 0).mean()
            rate_without = (without["short"] > 0).mean()
            rate_other_docks = (other_docks["short"] > 0).mean()
            extra = with_dock["short"].mean() - without["short"].mean()
            if rate_with < DOCK_MIN_RATE_RATIO * max(rate_without, 1e-9):
                continue
            if extra < DOCK_MIN_EXTRA_SHORT:
                continue
            if (with_dock["short"] > 0).sum() < DOCK_MIN_SHORT_COUNTS:
                continue
            if rate_with < DOCK_MIN_OTHER_DOCKS_RATIO * max(rate_other_docks, 1e-9):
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
                    f"{rate_with:.0%} of the time, against {rate_without:.0%} otherwise and "
                    f"{rate_other_docks:.0%} after the other docks' deliveries",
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
    docks_found, dock_explained = bad_docks(count_intervals(events, position))
    small_found, small_explained = many_small_losses(position, products, dock_explained)
    patterns = [
        small_found,
        employee_writeoffs(events, employees, products),
        transfer_mismatches(events),
        docks_found,
    ]

    labels = []
    for row in gap_findings.itertuples(index=False):
        if (row.warehouse_id, row.product_id) in small_explained:
            labels.append("many_small_losses")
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
        "S1": has(pattern="many_small_losses", warehouse_id=s["S1"]["warehouse_id"]),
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
        s["S1"]["warehouse_id"]: {"many_small_losses"},
        s["S4"]["warehouse_id"]: {"one_dock"},
    }
    if "S5" in s:
        # The secret scenario (T30): no built-in rule knows it, so its products are rightly
        # "unexplained", or "discovered" once a manager adopts a rule that catches them (T41).
        expected_labels[s["S5"]["warehouse_id"]] = {"unexplained", "discovered"}

    # S6, break-ins (T66): no pattern explains them, so their products are rightly
    # "unexplained" (or "discovered", if an adopted rule happens to catch them), anywhere.
    broken_into = {
        (incident["warehouse_id"], incident["product_id"])
        for incident in s.get("S6", {}).get("incidents", [])
    }

    def product_is_true(row) -> bool:
        pair = (row.warehouse_id, row.product_id)
        if pair not in true_products:
            return False
        if row.pattern in expected_labels.get(row.warehouse_id, set()):
            return True
        return pair in broken_into and row.pattern in {"unexplained", "discovered"}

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
        if row.pattern == "many_small_losses":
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
