"""Score a candidate rule against history (specs/agent.md, section 5.3; T30).

The discovery agent (T31) proposes rules: SQL queries that flag places, as warehouse and product
pairs. Backtesting asks "if this rule had been running, how good would its flags have been?",
using the real gaps in gold_daily_position. It gives three numbers:

- **precision**: the share of flagged pairs that really had a gap (at least MIN_GAP_UNITS
  missing). High means few false alarms.
- **explained loss**: the share of the money lost at *unexplained* pairs (real gaps that the
  four existing rules do not explain) that the flagged pairs cover. High means the rule finds
  the losses nobody could explain.
- **overlap**: the share of flagged pairs that the existing rules already explain. A rule that
  only re-finds known problems is not a discovery, so this should be low.

History is split in two by date (`split_periods`): a **development** period (the first two
thirds, about four months) that the agent may test against as often as it likes, and a
**held-out** period (the last third, about two months) that is scored only once, at the end.
Tuning a rule until it fits one stretch of history by luck is called **overfitting**; judging
it on data it was never tuned on is how we catch that.
"""

from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

MIN_GAP_UNITS = 3  # counting noise is at most a few units; 3+ missing is a real loss
PAIR = ["warehouse_id", "product_id"]


@dataclass(frozen=True)
class Period:
    name: str
    start: date  # first day included
    end: date  # last day included

    def contains(self, dates: pd.Series) -> pd.Series:
        days = pd.to_datetime(dates).dt.date
        return (days >= self.start) & (days <= self.end)


def split_periods(first_day: date, last_day: date) -> tuple[Period, Period]:
    """The development period (first two thirds) and the held-out period (the rest)."""
    days = (last_day - first_day).days + 1
    cut = first_day + timedelta(days=round(days * 2 / 3))
    return (
        Period("development", first_day, cut - timedelta(days=1)),
        Period("held-out", cut, last_day),
    )


@dataclass(frozen=True)
class Scores:
    period: str
    flagged: int  # distinct pairs the rule flagged
    precision: float
    explained_loss: float
    overlap: float
    real_gap_pairs: int  # pairs that really had a gap in the period
    unexplained_loss: float  # dollars lost at pairs the existing rules do not explain

    def text(self) -> str:
        return (
            f"{self.period}: {self.flagged} pair(s) flagged, precision {self.precision:.0%}, "
            f"explained loss {self.explained_loss:.0%} of ${self.unexplained_loss:,.0f} "
            f"unexplained, overlap with existing rules {self.overlap:.0%}"
        )


def known_pairs(findings: pd.DataFrame) -> set[tuple[str, str]]:
    """Pairs the existing rules already explain: product findings with a real pattern label."""
    explained = findings[(findings["level"] == "product") & (findings["pattern"] != "unexplained")]
    return set(zip(explained["warehouse_id"], explained["product_id"], strict=True))


def backtest(
    flags: pd.DataFrame,
    positions: pd.DataFrame,
    known: set[tuple[str, str]],
    period: Period,
) -> Scores:
    """Score a rule's flags for one period.

    flags:     the rule's output; needs warehouse_id and product_id (other columns are ignored)
    positions: gold_daily_position rows; needs warehouse_id, product_id, date, gap_units,
               gap_value
    known:     pairs the existing rules explain (from `known_pairs`)
    """
    in_period = positions[period.contains(positions["date"])]
    per_pair = in_period.groupby(PAIR).agg(
        gap_units=("gap_units", lambda s: s.fillna(0).sum()),
        gap_value=("gap_value", lambda s: s.fillna(0).clip(lower=0).sum()),
    )
    real = per_pair[per_pair["gap_units"] >= MIN_GAP_UNITS]
    real_pairs = set(real.index)
    # `.loc` with a True/False list per row; a bare `real[[...]]` would read an empty list as
    # "no columns" rather than "no rows" when nothing had a real gap.
    unexplained = real.loc[[pair not in known for pair in real.index]]
    unexplained_loss = float(unexplained["gap_value"].sum())

    flagged = set(zip(flags["warehouse_id"], flags["product_id"], strict=True))
    if not flagged:
        return Scores(period.name, 0, 0.0, 0.0, 0.0, len(real_pairs), unexplained_loss)
    covered = float(unexplained.loc[[p in flagged for p in unexplained.index], "gap_value"].sum())
    return Scores(
        period=period.name,
        flagged=len(flagged),
        precision=len(flagged & real_pairs) / len(flagged),
        explained_loss=covered / unexplained_loss if unexplained_loss else 0.0,
        overlap=len(flagged & known) / len(flagged),
        real_gap_pairs=len(real_pairs),
        unexplained_loss=unexplained_loss,
    )
