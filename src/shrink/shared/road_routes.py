"""Real road routes between warehouses, for the map (T61).

A truck does not drive in a straight line, so the map draws each transfer route along real
roads. The road shapes come from OSRM, a free open-source route planner built on OpenStreetMap
data, fetched once by `python -m shrink.shared.road_routes` and saved in `road_routes.json`
next to this file. The dashboard never calls OSRM itself, so the map works without it.

Routes are stored by the two end points' coordinates, not by warehouse id, so they stay right
whatever the warehouses are called. A route is stored once per pair of places and turned around
when needed. Map data (c) OpenStreetMap contributors, ODbL; the map shows the credit.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from shrink.shared.places import CITY_COORDINATES

ROUTES_FILE = Path(__file__).with_name("road_routes.json")
OSRM_URL = "https://router.project-osrm.org/route/v1/driving/{a_lon},{a_lat};{b_lon},{b_lat}"
POINT_SPACING_KM = 8  # keep about one point every 8 km: smooth at map zoom, small file


def route_key(a: tuple[float, float], b: tuple[float, float]) -> str:
    """The same key for A to B and B to A: both (lat, lon) points, rounded, in a fixed order."""
    first, second = sorted([(round(a[0], 4), round(a[1], 4)), (round(b[0], 4), round(b[1], 4))])
    return f"{first[0]},{first[1]}|{second[0]},{second[1]}"


def load_road_routes(path: Path = ROUTES_FILE) -> dict:
    """{key: {"from": [lat, lon], "km": ..., "hours": ..., "path": [[lat, lon], ...]}}, or {} if
    the file has not been built."""
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def road_path(routes: dict, a: tuple[float, float], b: tuple[float, float]):
    """The road from a to b as [[lat, lon], ...] plus its length in km, or (None, None) if no
    road route is saved for this pair (the map then falls back to a straight line)."""
    route = routes.get(route_key(a, b))
    if not route:
        return None, None
    path = route["path"]
    starts_at_a = (round(route["from"][0], 4), round(route["from"][1], 4)) == (
        round(a[0], 4),
        round(a[1], 4),
    )
    return (path if starts_at_a else list(reversed(path))), route["km"]


def _thin(points: list[list[float]], total_km: float) -> list[list[float]]:
    """Keep about one point per POINT_SPACING_KM, always keeping both ends."""
    keep = max(2, int(total_km / POINT_SPACING_KM))
    step = max(1, len(points) // keep)
    thinned = points[::step]
    if thinned[-1] != points[-1]:
        thinned.append(points[-1])
    return thinned


def fetch_route(a: tuple[float, float], b: tuple[float, float]) -> dict:
    """Ask OSRM for the driving route from a to b."""
    url = OSRM_URL.format(a_lat=a[0], a_lon=a[1], b_lat=b[0], b_lon=b[1])
    url += "?overview=full&geometries=geojson"
    request = urllib.request.Request(url, headers={"User-Agent": "shrink-poc-route-builder"})
    with urllib.request.urlopen(request, timeout=30) as response:
        body = json.load(response)
    if body.get("code") != "Ok":
        raise RuntimeError(f"OSRM could not route {a} -> {b}: {body.get('code')}")
    route = body["routes"][0]
    km = route["distance"] / 1000
    # OSRM gives [lon, lat]; the map wants [lat, lon].
    points = [[round(lat, 4), round(lon, 4)] for lon, lat in route["geometry"]["coordinates"]]
    return {
        "from": [a[0], a[1]],
        "km": round(km),
        "hours": round(route["duration"] / 3600, 1),
        "path": _thin(points, km),
    }


def build(places: dict[str, tuple[float, float]], pause_seconds: float = 1.0) -> dict:
    """Fetch the road route for every pair of places. The public OSRM server asks for light
    use, so this pauses between requests and is meant to run once, not on every page load."""
    names = sorted(places)
    routes = {}
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            routes[route_key(places[a], places[b])] = fetch_route(places[a], places[b])
            print(f"{a} -> {b}: {routes[route_key(places[a], places[b])]['km']} km")
            time.sleep(pause_seconds)
    return routes


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Fetch road routes between the generator's cities once, for the map."
    )
    parser.parse_args(argv)
    routes = build(dict(CITY_COORDINATES))
    ROUTES_FILE.write_text(json.dumps(routes, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Saved {len(routes)} routes to {ROUTES_FILE}")


if __name__ == "__main__":
    main()
