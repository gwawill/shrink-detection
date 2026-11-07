"""What a stock event is, and what a valid one looks like."""

EVENT_TYPES = (
    "received",
    "shipped",
    "transferred_out",
    "transferred_in",
    "sold",
    "returned",
    "counted",
    "adjusted",
)

# The sign each event type has on stock. "counted" is not a movement, it is a measurement.
# "adjusted" already carries its own sign in the quantity.
STOCK_SIGN = {
    "received": 1,
    "transferred_in": 1,
    "returned": 1,
    "shipped": -1,
    "transferred_out": -1,
    "sold": -1,
    "adjusted": 1,
}


def quantity_ok(event_type: str, quantity) -> bool:
    """A count can be zero (an empty shelf), an adjustment can go either way but not be zero,
    and every other movement must be a positive number of units."""
    if quantity is None:
        return False
    if event_type == "counted":
        return quantity >= 0
    if event_type == "adjusted":
        return quantity != 0
    return quantity > 0
