"""The brand the PoC wears: its name, a short description, colours and logo (T42, FR-32).

The real brand lives in `brand.local.json` at the project root. That file is gitignored, so the
repository itself never carries a real brand (NFR-18). When the file is missing, the built-in
neutral brand below is used, so a fresh checkout still works.

Only the labels change with the brand. The data, the planted scenarios and every score stay the
same.

T43 adds the brand's product lines (per product category) and warehouse names, which the data
generator uses. T44 uses the description in the agents' and notes' prompts.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from shrink.pipeline.config import VOLUME_PATH

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BRAND_FILE = PROJECT_ROOT / "brand.local.json"
# Where the upload puts a copy of the brand file (T44). The leading underscore keeps Bronze from
# loading it as a table, and the agents' SQL tool cannot read files in the Volume.
VOLUME_BRAND_PATH = "_brand/brand.local.json"
VOLUME_BRAND_FILE = Path(f"{VOLUME_PATH}/{VOLUME_BRAND_PATH}")

# A colour must be "#" plus six hex digits, such as "#fa5400". The dashboard puts these
# straight into its styles, so nothing else is allowed through.
_HEX_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
_COLOUR_KEYS = ("accent", "accent_2", "accent_dark", "accent_2_dark")
# The dashboard's overall look. "default" is the original soft look with gradients and shadows;
# "athletic" is flat black and white with bold uppercase headlines and pill buttons, in the
# style of big sportswear sites.
STYLES = ("default", "athletic")


@dataclass(frozen=True)
class Brand:
    name: str
    mark: str  # one to three letters, shown when there is no logo
    description: str  # how prompts describe the business, such as "a sportswear company"
    tagline: str
    logo: str | None = None  # a path inside dashboard/public, such as "brand/logo.svg"
    style: str = "default"  # one of STYLES
    # Optional colour overrides for the dashboard: accent and accent_2 for light mode, the
    # `_dark` versions for dark mode. Missing ones keep the dashboard's own colours.
    colours: dict[str, str] = field(default_factory=dict)
    # T43: product-line names for each product category, such as
    # {"running shoes": ["Pegasus", "Vomero"]}. A category that is not listed keeps the
    # generator's own made-up names.
    product_lines: dict[str, list[str]] = field(default_factory=dict)
    # T43: warehouse names and cities, in order (W1 first). Empty means the generator's own.
    warehouses: list[dict[str, str]] = field(default_factory=list)


NEUTRAL = Brand(
    name="Stride Athletics",
    mark="SA",
    description="a sportswear distribution company",
    tagline="Where stock is lost, how, and where it will be lost next",
)


def _text(values: dict, key: str, default: str, limit: int) -> str:
    value = values.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"brand: {key!r} must be a non-empty text")
    if len(value) > limit:
        raise ValueError(f"brand: {key!r} must be at most {limit} characters")
    return value.strip()


def _name(value, what: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 60:
        raise ValueError(f"brand: each {what} must be a text of 1 to 60 characters")
    return value.strip()


def _product_lines(value) -> dict[str, list[str]]:
    """{"category": ["line", ...]}. Which categories exist is checked by the generator, which
    owns the list of categories."""
    if not isinstance(value, dict):
        raise ValueError("brand: 'product_lines' must map each category to a list of names")
    lines = {}
    for category, names in value.items():
        if not isinstance(names, list) or not names:
            raise ValueError(f"brand: product_lines[{category!r}] must be a non-empty list")
        lines[str(category)] = [_name(name, "product line") for name in names]
    return lines


def _coordinate(item: dict, key: str, limit: float) -> float | None:
    value = item.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or abs(value) > limit:
        raise ValueError(f"brand: a warehouse's {key} must be a number from -{limit} to {limit}")
    return float(value)


def _warehouses(value) -> list[dict]:
    """[{"name": ..., "city": ..., "latitude": ..., "longitude": ...}, ...], W1 first. The
    coordinates are optional (T51): without them the generator uses the city's."""
    if not isinstance(value, list):
        raise ValueError("brand: 'warehouses' must be a list of {name, city}")
    warehouses = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("brand: each warehouse must be an object with a name and a city")
        latitude = _coordinate(item, "latitude", 90)
        longitude = _coordinate(item, "longitude", 180)
        if (latitude is None) != (longitude is None):
            raise ValueError("brand: give a warehouse both a latitude and a longitude, or neither")
        warehouses.append(
            {
                "name": _name(item.get("name"), "warehouse name"),
                "city": _name(item.get("city"), "city"),
                "latitude": latitude,
                "longitude": longitude,
            }
        )
    return warehouses


def parse_brand(values: dict) -> Brand:
    """Check a brand file's contents and turn them into a Brand. Raises ValueError with a plain
    message if something is wrong. Keys this step does not know are ignored, so later steps can
    add their own."""
    if not isinstance(values, dict):
        raise ValueError("brand: the file must hold one JSON object")
    name = _text(values, "name", "", 60)
    colours = values.get("colours", {})
    if not isinstance(colours, dict):
        raise ValueError("brand: 'colours' must be an object")
    for key, value in colours.items():
        if key not in _COLOUR_KEYS:
            raise ValueError(f"brand: unknown colour {key!r}; use {', '.join(_COLOUR_KEYS)}")
        if not isinstance(value, str) or not _HEX_COLOUR.match(value):
            raise ValueError(f"brand: colour {key!r} must look like #fa5400")
    logo = values.get("logo")
    if logo is not None and (not isinstance(logo, str) or ".." in logo or logo.startswith("/")):
        raise ValueError("brand: 'logo' must be a path in dashboard/public, like brand/logo.svg")
    style = values.get("style", "default")
    if style not in STYLES:
        raise ValueError(f"brand: 'style' must be one of {', '.join(STYLES)}")
    return Brand(
        product_lines=_product_lines(values.get("product_lines", {})),
        warehouses=_warehouses(values.get("warehouses", [])),
        name=name,
        mark=_text(values, "mark", name[:2].upper(), 3),
        description=_text(values, "description", NEUTRAL.description, 200),
        tagline=_text(values, "tagline", NEUTRAL.tagline, 120),
        logo=logo,
        style=style,
        colours=dict(colours),
    )


def load_brand(path: Path | None = None) -> Brand:
    """The brand in `path`, or the neutral brand if that file does not exist. A file that exists
    but is broken raises ValueError, rather than quietly falling back, so a typo is noticed.

    Without `path`, it looks in two places (T44): `brand.local.json` at the project root (on
    the PC), then the copy the upload puts in the Volume (on Databricks, where the gitignored
    file is not in the Git folder)."""
    if path is None:
        path = next((p for p in (BRAND_FILE, VOLUME_BRAND_FILE) if p.is_file()), BRAND_FILE)
    path = Path(path)
    if not path.is_file():
        return NEUTRAL
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"brand: {path.name} is not valid JSON ({error})") from None
    return parse_brand(values)
