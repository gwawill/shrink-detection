"""Everything the dashboard's map needs, in one answer (T52, FR-37).

Warehouses: each one's place on the map, the money and units lost there (counted like the
"Stock lost" headline), how many products came up short, the loss patterns found there, its
live alerts and its highest risk score. A warehouse with nothing
to report still appears, with zeros, so the map always shows every site.

Routes: every pair of warehouses that sent each other stock in the last 30 days (from
`recent_events`), plus every route detection flagged for arriving short (its `route` findings).
A route is `short` when detection flagged it; the map draws those in a warning colour.
"""

from sqlalchemy import Engine, and_, func, select
from sqlalchemy.orm import aliased

from shrink.db.models import Alert, Finding, RecentEvent, RiskScore, Warehouse
from shrink.shared.places import CITY_COORDINATES


def _all(engine: Engine, query) -> list[dict]:
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(query).mappings()]


def map_warehouses(engine: Engine) -> list[dict]:
    """One entry per warehouse, in id order."""
    places = {
        w["warehouse_id"]: w
        for w in _all(
            engine,
            select(
                Warehouse.warehouse_id,
                Warehouse.name,
                Warehouse.city,
                Warehouse.latitude,
                Warehouse.longitude,
            ),
        )
    }
    # The loss is counted like the "Stock lost" headline: each pattern finding's loss (it already
    # covers its products), plus the product losses no pattern explains. Counting only product
    # findings would miss losses that leave no count gap, such as fake write-offs, which are
    # recorded in the books. Rule-level findings are left out: their products are counted
    # one by one as "discovered".
    explained_by_product = Finding.pattern.in_(("unexplained", "discovered"))
    counts_towards_loss = ((Finding.level != "product") & (Finding.level != "rule")) | (
        (Finding.level == "product") & explained_by_product
    )
    losses = {
        row["warehouse_id"]: row
        for row in _all(
            engine,
            select(
                Finding.warehouse_id,
                func.coalesce(func.sum(Finding.units), 0).label("units"),
                func.coalesce(func.sum(Finding.value), 0.0).label("value"),
            )
            .where(counts_towards_loss)
            .group_by(Finding.warehouse_id),
        )
    }
    products_short = dict(
        (row["warehouse_id"], row["findings"])
        for row in _all(
            engine,
            select(Finding.warehouse_id, func.count().label("findings"))
            .where(Finding.level == "product")
            .group_by(Finding.warehouse_id),
        )
    )
    patterns: dict[str, set[str]] = {}
    for row in _all(
        engine,
        select(Finding.warehouse_id, Finding.pattern).where(Finding.level != "product").distinct(),
    ):
        patterns.setdefault(row["warehouse_id"], set()).add(row["pattern"])
    alerts = dict(
        (row["warehouse_id"], row["alerts"])
        for row in _all(
            engine,
            select(Alert.warehouse_id, func.count().label("alerts")).group_by(Alert.warehouse_id),
        )
    )
    risks = dict(
        (row["warehouse_id"], row["top_risk"])
        for row in _all(
            engine,
            select(
                RiskScore.warehouse_id, func.max(RiskScore.risk_score).label("top_risk")
            ).group_by(RiskScore.warehouse_id),
        )
    )

    # Every warehouse that has a place, plus any that only appear in the results (they show in
    # the list without a dot, until their location is published).
    found = set(places) | set(losses) | set(products_short) | set(alerts) | set(risks)
    ids = sorted((i for i in found if i), key=_id_order)
    result = []
    for warehouse_id in ids:
        place = places.get(warehouse_id, {})
        loss = losses.get(warehouse_id, {})
        result.append(
            {
                "warehouse_id": warehouse_id,
                "name": place.get("name"),
                "city": place.get("city"),
                **_location(place),
                "lost_value": float(loss.get("value", 0.0)),
                "lost_units": int(loss.get("units", 0)),
                "findings": int(products_short.get(warehouse_id, 0)),
                "patterns": sorted(patterns.get(warehouse_id, set())),
                "alerts": int(alerts.get(warehouse_id, 0)),
                "top_risk": risks.get(warehouse_id),
            }
        )
    return result


def map_routes(engine: Engine) -> list[dict]:
    """One entry per (from, to) route: recent transfers, and the short ones detection found."""
    sent, arrived = aliased(RecentEvent), aliased(RecentEvent)
    recent = _all(
        engine,
        select(
            sent.warehouse_id.label("from_warehouse_id"),
            arrived.warehouse_id.label("to_warehouse_id"),
            func.count().label("transfers"),
        )
        .join(
            arrived,
            and_(
                arrived.transfer_id == sent.transfer_id,
                arrived.event_type == "transferred_in",
            ),
        )
        .where(sent.event_type == "transferred_out")
        .group_by(sent.warehouse_id, arrived.warehouse_id),
    )
    flagged = _all(
        engine,
        select(
            Finding.warehouse_id.label("from_warehouse_id"),
            Finding.to_warehouse_id,
            Finding.events,
            Finding.units,
            Finding.value,
        ).where(Finding.level == "route"),
    )

    routes: dict[tuple[str, str], dict] = {}

    def route(origin: str, destination: str) -> dict:
        return routes.setdefault(
            (origin, destination),
            {
                "from_warehouse_id": origin,
                "to_warehouse_id": destination,
                "recent_transfers": 0,
                "short": False,
                "short_transfers": 0,
                "units_lost": 0,
                "value_lost": 0.0,
            },
        )

    for row in recent:
        route(row["from_warehouse_id"], row["to_warehouse_id"])["recent_transfers"] = int(
            row["transfers"]
        )
    for row in flagged:
        entry = route(row["from_warehouse_id"], row["to_warehouse_id"])
        entry["short"] = True
        entry["short_transfers"] += int(row["events"] or 0)
        entry["units_lost"] += int(row["units"] or 0)
        entry["value_lost"] += float(row["value"] or 0.0)
    return sorted(
        routes.values(),
        key=lambda r: (_id_order(r["from_warehouse_id"]), _id_order(r["to_warehouse_id"])),
    )


def _location(place: dict) -> dict:
    """The warehouse's published location; until it is published (T51), its city's, marked as
    `location_from_city` so the map can say the dot is approximate. None if neither is known."""
    latitude, longitude = place.get("latitude"), place.get("longitude")
    if latitude is not None and longitude is not None:
        return {"latitude": latitude, "longitude": longitude, "location_from_city": False}
    city = CITY_COORDINATES.get(place.get("city") or "")
    if city:
        return {"latitude": city[0], "longitude": city[1], "location_from_city": True}
    return {"latitude": None, "longitude": None, "location_from_city": False}


def _id_order(warehouse_id: str):
    """W2 before W10: by number when the id is W plus a number."""
    digits = warehouse_id[1:]
    return (0, int(digits), "") if digits.isdigit() else (1, 0, warehouse_id)
