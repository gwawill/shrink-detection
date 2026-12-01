"""Tests for the real road routes on the map (T61)."""

import json

from shrink.shared.places import CITY_COORDINATES
from shrink.shared.road_routes import ROUTES_FILE, load_road_routes, road_path, route_key

MEMPHIS, ALLENTOWN = CITY_COORDINATES["Memphis"], CITY_COORDINATES["Allentown"]


def test_the_key_is_the_same_in_both_directions():
    assert route_key(MEMPHIS, ALLENTOWN) == route_key(ALLENTOWN, MEMPHIS)


def test_every_pair_of_cities_has_a_saved_road():
    """The saved file covers all 28 pairs of the generator's 8 cities, each a real road path
    (many points, longer than the straight line)."""
    routes = load_road_routes()
    assert len(routes) == 28
    for route in routes.values():
        assert len(route["path"]) > 10
        assert route["km"] > 0 and route["hours"] > 0


def test_a_road_is_turned_around_for_the_other_direction():
    routes = load_road_routes()
    there, km = road_path(routes, MEMPHIS, ALLENTOWN)
    back, km_back = road_path(routes, ALLENTOWN, MEMPHIS)
    assert km == km_back > 1000  # Memphis to Allentown is well over 1,000 km by road
    assert there == list(reversed(back))
    # Each path starts near its own starting city.
    assert abs(there[0][0] - MEMPHIS[0]) < 0.5 and abs(there[0][1] - MEMPHIS[1]) < 0.5
    assert abs(back[0][0] - ALLENTOWN[0]) < 0.5 and abs(back[0][1] - ALLENTOWN[1]) < 0.5


def test_an_unknown_pair_or_a_missing_file_gives_no_path(tmp_path):
    assert road_path(load_road_routes(), (1.0, 2.0), (3.0, 4.0)) == (None, None)
    assert load_road_routes(tmp_path / "none.json") == {}


def test_the_saved_file_is_valid_json():
    json.loads(ROUTES_FILE.read_text(encoding="utf-8"))
