"""Tests for the brand file (T42: FR-32, FR-33, NFR-18)."""

import json
import subprocess

import pytest
from fastapi.testclient import TestClient

from shrink.api.app import create_app
from shrink.brand import BRAND_FILE, NEUTRAL, PROJECT_ROOT, load_brand, parse_brand


def write(tmp_path, values) -> object:
    path = tmp_path / "brand.local.json"
    path.write_text(json.dumps(values), encoding="utf-8")
    return path


def test_missing_file_gives_the_neutral_brand(tmp_path):
    assert load_brand(tmp_path / "nothing-here.json") == NEUTRAL


def test_local_file_is_used_when_it_exists(tmp_path):
    path = write(
        tmp_path,
        {
            "name": "Acme Sport",
            "mark": "AS",
            "description": "Acme Sport, a running brand",
            "logo": "brand/logo.svg",
            "style": "athletic",
            "colours": {"accent": "#111111", "accent_2_dark": "#FA5400"},
        },
    )
    brand = load_brand(path)
    assert brand.style == "athletic"
    assert brand.name == "Acme Sport"
    assert brand.mark == "AS"
    assert brand.description == "Acme Sport, a running brand"
    assert brand.tagline == NEUTRAL.tagline  # not given, so the default
    assert brand.logo == "brand/logo.svg"
    assert brand.colours == {"accent": "#111111", "accent_2_dark": "#FA5400"}


def test_only_the_name_is_required(tmp_path):
    brand = load_brand(write(tmp_path, {"name": "Acme"}))
    assert brand.mark == "AC"
    assert brand.logo is None
    assert brand.style == "default"
    assert brand.colours == {}


def test_keys_for_later_steps_are_ignored():
    assert parse_brand({"name": "Acme", "product_lines": {}}).name == "Acme"


@pytest.mark.parametrize(
    "values, message",
    [
        ({}, "'name'"),
        ({"name": "  "}, "'name'"),
        ({"name": "Acme", "mark": "ABCD"}, "'mark'"),
        ({"name": "Acme", "colours": {"accent": "red"}}, "#fa5400"),
        ({"name": "Acme", "colours": {"accent": "#111; color: red"}}, "#fa5400"),
        ({"name": "Acme", "colours": {"background": "#111111"}}, "unknown colour"),
        ({"name": "Acme", "logo": "../secrets/key.pem"}, "'logo'"),
        ({"name": "Acme", "logo": "/etc/logo.svg"}, "'logo'"),
        ({"name": "Acme", "style": "fancy"}, "'style'"),
    ],
)
def test_broken_values_are_refused_with_a_plain_message(values, message):
    with pytest.raises(ValueError, match=message):
        parse_brand(values)


def test_a_broken_file_is_an_error_not_a_quiet_fallback(tmp_path):
    path = tmp_path / "brand.local.json"
    path.write_text("{ not json", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        load_brand(path)


def test_the_brand_route_returns_the_brand(tmp_path):
    brand = load_brand(write(tmp_path, {"name": "Acme", "colours": {"accent": "#111111"}}))
    client = TestClient(create_app(lambda: None, lambda: None, get_brand=lambda: brand))
    body = client.get("/brand").json()
    assert body["name"] == "Acme"
    assert body["mark"] == "AC"
    assert body["colours"] == {"accent": "#111111"}
    assert body["logo"] is None


def test_the_brand_route_falls_back_to_neutral(tmp_path):
    missing = tmp_path / "nothing-here.json"
    client = TestClient(
        create_app(lambda: None, lambda: None, get_brand=lambda: load_brand(missing))
    )
    assert client.get("/brand").json()["name"] == NEUTRAL.name


def test_git_ignores_the_brand_file_and_the_logo():
    """NFR-18: the real brand never reaches git."""
    for path in (BRAND_FILE, PROJECT_ROOT / "dashboard" / "public" / "brand" / "logo.svg"):
        result = subprocess.run(
            ["git", "check-ignore", "-q", str(path)], cwd=PROJECT_ROOT, check=False
        )
        assert result.returncode == 0, f"{path} is not gitignored"
