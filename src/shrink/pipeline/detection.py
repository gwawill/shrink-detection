"""Where is stock being lost? Turn Gold's count gaps into findings (FR-7).

One finding per warehouse and product that breaks either rule:

- large_gap:    a single count is short by at least LARGE_GAP_UNITS.
- repeated_gap: at least REPEAT_MIN_GAPS counts came up short, adding up to at least
                REPEAT_MIN_TOTAL units.

Why these numbers: counting noise is at most 2 units per miscount. One count's gap from noise is
at most 4 (an earlier miscount reversing plus a new one), so 5 or more cannot be noise. And a
miscount always reverses at the next count, so noise alone never adds up to more than 2 units
for one product; 3 or more short, over two or more counts, is a real, repeating loss.
"""

import pandas as pd

LARGE_GAP_UNITS = 5
REPEAT_MIN_GAPS = 2
REPEAT_MIN_TOTAL = 3

FINDING_COLUMNS = [
    "finding_id",
    "warehouse_id",
    "product_id",
    "rules",
    "first_short_date",
    "last_short_date",
    "short_counts",
    "gap_units",
    "gap_value",
    "biggest_gap",
    "pattern",
]

# The same columns as a Spark schema. Spark cannot guess the type of `pattern` while it is
# still empty, so the notebook passes this when saving.
FINDINGS_SCHEMA = (
    "finding_id string, warehouse_id string, product_id string, rules string, "
    "first_short_date date, last_short_date date, short_counts long, gap_units long, "
    "gap_value double, biggest_gap long, pattern string"
)


def find_gap_findings(position: pd.DataFrame) -> pd.DataFrame:
    """`position` is the Gold daily-position table (or part of it). Returns the findings, the
    biggest dollar loss first. `pattern` is left empty here; T10 fills it in."""
    gaps = position[position["gap_units"].notna()].copy()
    gaps["gap_units"] = gaps["gap_units"].astype(int)
    short = gaps[gaps["gap_units"] > 0]

    pair = ["warehouse_id", "product_id"]
    per_pair = gaps.groupby(pair).agg(
        gap_units=("gap_units", "sum"),
        gap_value=("gap_value", "sum"),
        biggest_gap=("gap_units", "max"),
    )
    per_pair = per_pair.join(
        short.groupby(pair).agg(
            short_counts=("gap_units", "size"),
            first_short_date=("date", "min"),
            last_short_date=("date", "max"),
        ),
        how="left",
    )
    per_pair["short_counts"] = per_pair["short_counts"].fillna(0).astype(int)

    large = per_pair["biggest_gap"] >= LARGE_GAP_UNITS
    repeated = (per_pair["short_counts"] >= REPEAT_MIN_GAPS) & (
        per_pair["gap_units"] >= REPEAT_MIN_TOTAL
    )
    per_pair["rules"] = [
        ",".join(name for name, hit in (("large_gap", a), ("repeated_gap", b)) if hit)
        for a, b in zip(large, repeated, strict=True)
    ]

    findings = per_pair[large | repeated].reset_index()
    findings["finding_id"] = "F-" + findings["warehouse_id"] + "-" + findings["product_id"]
    findings["gap_value"] = findings["gap_value"].astype(float).round(2)
    findings["pattern"] = None
    findings = findings.sort_values(["gap_value", "finding_id"], ascending=[False, True])
    return findings[FINDING_COLUMNS].reset_index(drop=True)
