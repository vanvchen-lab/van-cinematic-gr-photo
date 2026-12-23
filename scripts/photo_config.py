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
MODELS = load("models")
QUALITY = load("quality")
PROTECTION = load("protection")
COMPOSITION = load("composition")
