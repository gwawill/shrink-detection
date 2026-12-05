"""Everything the dashboard's map needs, in one answer (T52, FR-37).

Warehouses: each one's place on the map, the money and units lost there (counted like the
"Stock lost" headline), how many products came up short, the loss patterns found there, its
live alerts and its highest risk score. A warehouse with nothing
to report still appears, with zeros, so the map always shows every site.

Routes: every pair of warehouses that sent each other stock in the last 30 days (from
`recent_events`), plus every route detection flagged for arriving short (its `route` findings).
A route is `short` when detection flagged it; the map draws those in a warning colour.

Area crime (T63): each warehouse's city's real property-crime rate, from the saved FBI figures,
and a hint on whether to look outside or inside first. It is context for a person reading the
map; detection, findings and the agents never use it (NFR-21).
"""

from statistics import median

from sqlalchemy import Connection, Engine, and_, func, select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import aliased

from shrink.db.models import Alert, Finding, RecentEvent, RiskScore, SiteActivity, Warehouse
from shrink.shared.area_crime import city_crime, load_area_crime
from shrink.shared.places import CITY_COORDINATES
from shrink.shared.road_routes import load_road_routes, road_path


def _all(engine: Engine | Connection, query) -> list[dict]:
    """The query's rows as dicts. Given an open connection (F3), it uses that one, so a page's
    many queries share one connection instead of opening one each."""
    if isinstance(engine, Connection):
        return [dict(row) for row in engine.execute(query).mappings()]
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
    _add_ranking(engine, result)
    _add_area_crime(result, load_area_crime())
    return result


def _add_area_crime(warehouses: list[dict], crime: dict) -> None:
    """T63: give each warehouse its city's crime rate, and a hint on where to look first.

    The hint compares each site with the other warehouses on the map, not with the US: big
    cities are nearly all above the US average, so "above average" would say little. A site with
    a loss per 1,000 visits at or above the middle of the map has a high loss; one in a city with
    a crime ratio at or above the middle is in one of the higher-crime areas.
    - high loss, higher-crime area: "outside" (check fences, gates and cameras first)
    - high loss, lower-crime area: "inside" (check staff, process and paperwork first)
    - low loss: "low"
    Without both figures, or with fewer than two sites to compare, there is no hint."""
    for warehouse in warehouses:
        figures = city_crime(crime, warehouse.get("city"))
        warehouse["area_crime"] = (
            {
                "rate": figures["rate"],
                "us_rate": crime["us_rate"],
                "ratio_to_us": figures["ratio_to_us"],
                "year": crime["year"],
                "agency": figures["agency"],
                "source": crime["source"],
            }
            if figures
            else None
        )
        warehouse["area_reading"] = None

    both = [w for w in warehouses if w["area_crime"] and w.get("loss_per_1000_visits") is not None]
    if len(both) < 2:
        return
    loss_middle = median(w["loss_per_1000_visits"] for w in both)
    crime_middle = median(w["area_crime"]["ratio_to_us"] for w in both)
    for warehouse in both:
        if warehouse["loss_per_1000_visits"] < loss_middle:
            warehouse["area_reading"] = "low"
        elif warehouse["area_crime"]["ratio_to_us"] >= crime_middle:
            warehouse["area_reading"] = "outside"
        else:
            warehouse["area_reading"] = "inside"


def _add_ranking(engine: Engine, warehouses: list[dict]) -> None:
    """T60: rank the sites, like a location-data company's rankings. For each warehouse:
    average weekly visits, its activity rank (1 = busiest), its money lost per 1,000 visits
    (money lost divided by all its visits, times 1,000), and its rank by that (1 = worst). A
    busy site then is not blamed just for being busy. Warehouses without site activity get
    empty values and no rank."""
    try:
        activity = {
            row["warehouse_id"]: row
            for row in _all(
                engine,
                select(
                    SiteActivity.warehouse_id,
                    func.sum(SiteActivity.visits).label("visits"),
                    func.count().label("weeks"),
                ).group_by(SiteActivity.warehouse_id),
            )
        }
    except (ProgrammingError, OperationalError):
        # The site_activity table does not exist yet (migration 0007 not run). The ranking is
        # extra information, so the map still works, just without ranks.
        activity = {}
    for warehouse in warehouses:
        row = activity.get(warehouse["warehouse_id"])
        visits = int(row["visits"]) if row and row["visits"] else 0
        warehouse["weekly_visits"] = round(visits / row["weeks"]) if visits else None
        warehouse["loss_per_1000_visits"] = (
            round(warehouse["lost_value"] / visits * 1000, 2) if visits else None
        )
    for field, rank in (
        ("weekly_visits", "activity_rank"),
        ("loss_per_1000_visits", "loss_rate_rank"),
    ):
        ranked = sorted(
            (w for w in warehouses if w[field] is not None), key=lambda w: w[field], reverse=True
        )
        for position, warehouse in enumerate(ranked, start=1):
            warehouse[rank] = position
        for warehouse in warehouses:
            warehouse.setdefault(rank, None)


def map_routes(engine: Engine, locations: dict | None = None) -> list[dict]:
    """One entry per (from, to) route: recent transfers, and the short ones detection found.

    `locations` ({warehouse id: (lat, lon)}) lets each route carry its real road path and length
    (T61), from the saved road routes; without it, or without a saved road for that pair, the
    route has no path and the map draws a straight line."""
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

    roads = load_road_routes()
    for entry in routes.values():
        a = (locations or {}).get(entry["from_warehouse_id"])
        b = (locations or {}).get(entry["to_warehouse_id"])
        path, km = road_path(roads, a, b) if a and b else (None, None)
        entry["path"], entry["road_km"] = path, km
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
