"""Shared, ordered settings. Only standard library imports for setup tools."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "config"


def load(name):
    return json.loads((ROOT / (name + ".json")).read_text(encoding="utf-8"))


DEFAULTS = load("defaults")
FORMATS = DEFAULTS["formats"]
MODELS = load("models")
QUALITY = load("quality")
PROTECTION = load("protection")
COMPOSITION = load("composition")
