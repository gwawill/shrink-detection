"""Adopted rules in daily detection (T41: FR-30, SC-19, SC-20).

A manager adopts one of the explorer's rules (T40). Each day, `04_detection` runs every adopted
rule on Silver, which gives the places it flags: (warehouse, product) pairs. This module turns
those flags into findings, next to the four built-in pattern checks:

- Product findings the four checks could not explain ("unexplained") and the rule flags are
  relabelled `discovered`, with the rule's name added to `rules`. Findings a known pattern
  already explains keep their label: the known pattern stays the explanation.
- Each rule also gets one finding of its own, at level `rule`, which sums up what it found. On
  the dashboard it becomes a card under "How stock is being lost", like the other patterns.

It is plain pandas, so it is tested on the PC; the notebook only runs the SQL.
"""

from dataclasses import dataclass, field

import pandas as pd

DISCOVERED = "discovered"
RULE_LEVEL = "rule"


@dataclass
class AdoptedRule:
    check_id: int
    name: str
    hypothesis: str
    flagged: set[tuple[str, str]] = field(default_factory=set)  # (warehouse_id, product_id)

    @property
    def label(self) -> str:
        """How the rule is named in `rules`, for example "rule 2: Returns without sales"."""
        return f"rule {self.check_id}: {self.name}"


def apply_adopted_rules(findings: pd.DataFrame, rules: list[AdoptedRule]) -> pd.DataFrame:
    """The findings with each rule's relabelled product findings and its own summary finding."""
    findings = findings.copy()
    product = findings["level"] == "product"
    summaries = []
    for rule in rules:
        pairs = pd.Series(
            list(zip(findings["warehouse_id"], findings["product_id"], strict=True)),
            index=findings.index,
        )
        flagged = product & pairs.isin(rule.flagged)
        newly = flagged & (findings["pattern"] == "unexplained")
        findings.loc[newly, "pattern"] = DISCOVERED
        findings.loc[newly, "rules"] = findings.loc[newly, "rules"].fillna("") + f"; {rule.label}"
        summaries.append(_summary(rule, findings[flagged], int(newly.sum())))
    if summaries:
        findings = pd.concat([findings, pd.DataFrame(summaries)], ignore_index=True)
    return findings


def _summary(rule: AdoptedRule, hits: pd.DataFrame, newly: int) -> dict:
    warehouses = sorted({w for w, _ in rule.flagged})
    units = int(hits["units"].fillna(0).sum())
    value = float(hits["value"].fillna(0).sum())
    return {
        "finding_id": f"R-{rule.check_id}",
        "level": RULE_LEVEL,
        "pattern": DISCOVERED,
        "warehouse_id": warehouses[0] if len(warehouses) == 1 else None,
        "product_id": None,
        "employee_id": None,
        "dock_id": None,
        "to_warehouse_id": None,
        "rules": rule.label,
        "first_date": hits["first_date"].min() if len(hits) else None,
        "last_date": hits["last_date"].max() if len(hits) else None,
        "events": int(hits["events"].fillna(0).sum()),
        "units": units,
        "value": round(value, 2),
        "anomaly_score": None,
        "evidence": (
            f"{rule.name}: {rule.hypothesis} The rule flags {len(rule.flagged)} place(s); "
            f"{len(hits)} of them have a stock loss, {units} units (${value:,.0f}) in all. "
            f"{newly} of those losses had no other explanation."
        ),
    }
