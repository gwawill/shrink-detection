"""Data-quality rules for stock events: what makes a row broken, and the reason it is given.

Silver checks the rules in this order and gives each broken row the reason of the **first** rule
it fails. The Silver notebook builds the same checks in Spark, in the same order; the pure-Python
version here is what the local tests use.
"""

from shrink.shared.events import EVENT_TYPES, quantity_ok

# Reason codes, in the order they are checked.
REASONS = (
    "missing_event_time",
    "unknown_event_type",
    "missing_product",
    "unknown_product",
    "unknown_warehouse",
    "bad_quantity",
)


def _missing(value) -> bool:
    # pandas uses NaN / NaT / NA for "no value"; `value != value` is True only for those.
    return value is None or value != value


def find_problem(row: dict, product_ids: set[str], warehouse_ids: set[str]) -> str | None:
    """Return the reason code for a broken event row, or None if the row is fine."""
    if _missing(row.get("event_time")):
        return "missing_event_time"
    if row.get("event_type") not in EVENT_TYPES:
        return "unknown_event_type"
    if _missing(row.get("product_id")):
        return "missing_product"
    if row["product_id"] not in product_ids:
        return "unknown_product"
    if row.get("warehouse_id") not in warehouse_ids:
        return "unknown_warehouse"
    quantity = row.get("quantity")
    if _missing(quantity) or not quantity_ok(row["event_type"], quantity):
        return "bad_quantity"
    return None
