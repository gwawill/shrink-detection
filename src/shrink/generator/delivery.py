"""Make the clean events look like a real system's delivery: a few duplicates and broken rows.

Real source systems sometimes send the same event twice, or send rows with missing or nonsense
values. Silver (T07) has to clean that up. This module adds those problems on purpose and writes
a data-quality key that lists every one, so we can prove Silver catches them all.

It uses its own random generator, so the clean events and the shrink answer key do not change.
"""

import numpy as np
import pandas as pd

from shrink.generator.config import GeneratorConfig
from shrink.pipeline.quality import REASONS


def deliver(cfg: GeneratorConfig, clean: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Return the events as delivered (clean + duplicates + broken rows) and the quality key."""
    rng = np.random.default_rng([cfg.seed, 1])  # separate stream, derived from the same seed

    # Duplicates: exact copies of real events, same event id. Silver keeps one of each.
    n_duplicates = round(len(clean) * cfg.duplicate_rate)
    duplicate_rows = np.sort(rng.choice(len(clean), size=n_duplicates, replace=False))
    duplicates = clean.iloc[duplicate_rows].copy()

    # Broken rows: copies of real events with a new id and one thing spoiled.
    broken_parts = []
    key_broken = []
    sold = np.flatnonzero(clean["event_type"].to_numpy() == "sold")
    for reason in REASONS:
        pool = sold if reason == "bad_quantity" else np.arange(len(clean))
        picked = rng.choice(pool, size=cfg.broken_rows_per_reason, replace=False)
        rows = clean.iloc[np.sort(picked)].copy()
        rows["event_id"] = [f"EVX{len(key_broken) + i + 1:06d}" for i in range(len(rows))]
        _spoil(rows, reason)
        broken_parts.append(rows)
        key_broken += [{"event_id": e, "reason": reason} for e in rows["event_id"]]

    delivered = pd.concat([clean, duplicates, *broken_parts], ignore_index=True)
    # Writing "no value" into a column can quietly change its type (for example the time column's
    # precision, or text becoming a generic object). Give every column its original type back.
    delivered = delivered.astype(clean.dtypes.to_dict())
    # Mix everything back into time order; rows with no time go last.
    delivered = delivered.sort_values("event_time", kind="stable", na_position="last")
    delivered = delivered.reset_index(drop=True)

    key = {
        "clean_events": len(clean),
        "delivered_rows": len(delivered),
        "duplicate_rows": n_duplicates,
        "duplicate_event_ids": sorted(duplicates["event_id"].tolist()),
        "broken_rows": key_broken,
    }
    return delivered, key


def _spoil(rows: pd.DataFrame, reason: str) -> None:
    if reason == "missing_event_time":
        rows["event_time"] = pd.NaT
    elif reason == "unknown_event_type":
        rows["event_type"] = "sale"  # not one of our event types
    elif reason == "missing_product":
        rows["product_id"] = None
    elif reason == "unknown_product":
        rows["product_id"] = "P999"
    elif reason == "unknown_warehouse":
        rows["warehouse_id"] = "W9"
    elif reason == "bad_quantity":
        rows["quantity"] = -rows["quantity"]  # a sale of minus 3 units
    else:
        raise ValueError(f"No way to spoil a row for reason {reason!r}")
