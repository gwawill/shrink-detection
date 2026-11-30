"""The brand the PoC wears: its name, a short description, colours and logo (T42, FR-32).

The real brand lives in `brand.local.json` at the project root. That file is gitignored, so the
repository itself never carries a real brand (NFR-18). When the file is missing, the built-in
neutral brand below is used, so a fresh checkout still works.

Only the labels change with the brand. The data, the planted scenarios and every score stay the
same.

Later steps add the brand's product lines and warehouse names (T43) and use the description in
the agents' and notes' prompts (T44).
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BRAND_FILE = PROJECT_ROOT / "brand.local.json"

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
        name=name,
        mark=_text(values, "mark", name[:2].upper(), 3),
        description=_text(values, "description", NEUTRAL.description, 200),
        tagline=_text(values, "tagline", NEUTRAL.tagline, 120),
        logo=logo,
        style=style,
        colours=dict(colours),
    )


def load_brand(path: Path | None = None) -> Brand:
    """The brand in `path` (by default `brand.local.json` at the project root), or the neutral
    brand if that file does not exist. A file that exists but is broken raises ValueError,
    rather than quietly falling back, so a typo is noticed."""
    path = BRAND_FILE if path is None else Path(path)
    if not path.is_file():
        return NEUTRAL
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"brand: {path.name} is not valid JSON ({error})") from None
    return parse_brand(values)
