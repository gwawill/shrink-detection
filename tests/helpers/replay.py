"""Test-only replay of the expected-stock rule.

The real, shared version is built in T08. Until then the tests use this simple one.
"""

from collections import defaultdict

import pandas as pd

from shrink.generator.events import STOCK_SIGN


def gaps_by_pair(events: pd.DataFrame) -> dict[tuple[str, str], list[tuple[pd.Timestamp, int]]]:
    """Replay events in order. For each (warehouse, product), return (count time, gap) for every
    count after the first, where gap = expected stock minus counted stock."""
    book: dict[tuple[str, str], int] = {}
    gaps: dict[tuple[str, str], list] = defaultdict(list)
    for row in events.sort_values("event_id").itertuples(index=False):
        key = (row.warehouse_id, row.product_id)
        if row.event_type == "counted":
            if key in book:
                gaps[key].append((row.event_time, book[key] - row.quantity))
            book[key] = row.quantity
        else:
            book[key] += STOCK_SIGN[row.event_type] * row.quantity
    return gaps


def count_gaps(events: pd.DataFrame) -> list[int]:
    """Every gap, from every pair, as a flat list."""
    return [gap for pair in gaps_by_pair(events).values() for _, gap in pair]
