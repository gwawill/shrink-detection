"""Tests for branded product and warehouse names (T43: FR-34, SC-21).

The test brand is made up on purpose, so no real brand appears in the repository (NFR-18).
"""

import re

import pandas as pd
import pytest

from shrink.brand import NEUTRAL, parse_brand
from shrink.generator import GeneratorConfig, generate
from shrink.generator.world import CATEGORIES, style_code

# Every planted scenario, including the secret fifth one, so SC-21 covers them all.
SMALL = GeneratorConfig(days=60, n_products=40, live_days=2, plant_hidden=True)

TEST_BRAND = parse_brand(
    {
        "name": "Acme",
        "product_lines": {
            "running shoes": ["Rocket", "Comet"],
            "tops": ["Breeze Tee"],
        },
        "warehouses": [{"name": f"Acme Hub {i}", "city": f"Town {i}"} for i in range(1, 9)],
    }
)


@pytest.fixture(scope="module")
def plain():
    return generate(SMALL)


@pytest.fixture(scope="module")
def branded():
    return generate(SMALL, TEST_BRAND)


def test_events_and_answer_keys_are_identical_with_any_brand(plain, branded):
    """SC-21: the same seed gives the same data whatever the brand; only names change."""
    pd.testing.assert_frame_equal(plain.events, branded.events)
    pd.testing.assert_frame_equal(plain.delivered_events, branded.delivered_events)
    pd.testing.assert_frame_equal(plain.live_events, branded.live_events)
    assert plain.answer_key == branded.answer_key
    assert plain.hidden_key == branded.hidden_key
    assert plain.quality_key == branded.quality_key
    pd.testing.assert_frame_equal(plain.world.employees, branded.world.employees)
    pd.testing.assert_frame_equal(plain.world.docks, branded.world.docks)


def test_only_product_names_change(plain, branded):
    same = ["product_id", "category", "unit_price", "style_code"]
    pd.testing.assert_frame_equal(plain.world.products[same], branded.world.products[same])

    products = branded.world.products
    for row in products.itertuples():
        if row.category == "running shoes":
            assert re.fullmatch(r"Acme (Rocket|Comet) [1-9]", row.name)
        elif row.category == "tops":
            assert re.fullmatch(r"Acme Breeze Tee [1-9]", row.name)
        else:  # a category the brand does not list keeps the generator's own name
            assert row.name == plain.world.products.loc[row.Index, "name"]


def test_neutral_names_are_unchanged(plain):
    """Without a brand, products keep the original made-up names, like "Swift Tops 4"."""
    for row in plain.world.products.itertuples():
        assert re.fullmatch(r"\w+ [\w ]+ [1-9]", row.name)
        assert not row.name.startswith(NEUTRAL.name)


def test_warehouses_take_the_brand_names(plain, branded):
    warehouses = branded.world.warehouses
    assert list(warehouses["warehouse_id"]) == list(plain.world.warehouses["warehouse_id"])
    assert list(warehouses["name"]) == [f"Acme Hub {i}" for i in range(1, 6)]
    assert list(warehouses["city"]) == [f"Town {i}" for i in range(1, 6)]


def test_style_codes_look_real_and_never_change():
    codes = [style_code(i) for i in range(1, 201)]
    assert all(re.fullmatch(r"[A-Z]{2}\d{4}-\d{3}", code) for code in codes)
    assert codes == [style_code(i) for i in range(1, 201)]  # the same every time
    assert len(set(codes)) == len(codes)  # one per product


def test_unknown_categories_are_refused():
    brand = parse_brand({"name": "Acme", "product_lines": {"hats": ["Top"]}})
    with pytest.raises(ValueError, match="unknown categories"):
        generate(SMALL, brand)


def test_too_few_warehouses_are_refused():
    brand = parse_brand({"name": "Acme", "warehouses": [{"name": "Hub", "city": "Town"}]})
    with pytest.raises(ValueError, match="5 are needed"):
        generate(SMALL, brand)


@pytest.mark.parametrize(
    "values, message",
    [
        ({"product_lines": ["Rocket"]}, "'product_lines'"),
        ({"product_lines": {"tops": []}}, "non-empty list"),
        ({"product_lines": {"tops": [""]}}, "product line"),
        ({"warehouses": {"name": "Hub"}}, "'warehouses'"),
        ({"warehouses": [{"name": "Hub"}]}, "city"),
    ],
)
def test_broken_lines_and_warehouses_are_refused(values, message):
    with pytest.raises(ValueError, match=message):
        parse_brand({"name": "Acme", **values})


def test_every_category_can_be_branded():
    assert {category for category, _, _ in CATEGORIES} == {
        "running shoes",
        "basketball shoes",
        "lifestyle shoes",
        "tops",
        "bottoms",
        "accessories",
        "equipment",
    }
