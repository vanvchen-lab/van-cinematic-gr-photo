"""Shared, ordered settings. Only standard library imports for setup tools."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "config"


def load(name):
    return json.loads((ROOT / (name + ".json")).read_text(encoding="utf-8"))


DEFAULTS = load("defaults")
FORMATS = DEFAULTS["formats"]
RICH_PALETTE = DEFAULTS.get("rich_palette", "rich-v3")
if RICH_PALETTE != "rich-v3":
    raise ValueError("rich_palette must be rich-v3")
DELIVERY = DEFAULTS["delivery"]
DELIVERY_ROTATE_DEFAULT = bool(DELIVERY["rotate_default"])
DELIVERY_ROTATION_DEGREES = int(DELIVERY["rotation_degrees_clockwise"])
DELIVERY_ROTATE_FORMATS = tuple(DELIVERY["rotate_formats"])
DELIVERY_NO_ROTATE_FORMATS = tuple(DELIVERY["no_rotate_formats"])
if DELIVERY_ROTATION_DEGREES != 90:
    raise ValueError("delivery rotation must remain 90 degrees clockwise")
if set(DELIVERY_ROTATE_FORMATS) | set(DELIVERY_NO_ROTATE_FORMATS) != set(FORMATS):
    raise ValueError("delivery formats must cover every configured format")
if set(DELIVERY_ROTATE_FORMATS) & set(DELIVERY_NO_ROTATE_FORMATS):
    raise ValueError("delivery formats cannot rotate and not rotate at the same time")
MODELS = load("models")
QUALITY = load("quality")
PROTECTION = load("protection")
COMPOSITION = load("composition")
