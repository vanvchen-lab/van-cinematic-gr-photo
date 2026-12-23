"""Check that user-facing rules and runtime defaults describe one contract."""

from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def fail(message: str) -> None:
    raise SystemExit("rule-sync FAIL: " + message)


def main() -> int:
    defaults_path = ROOT / "config" / "defaults.json"
    recipes_path = ROOT / "config" / "recipes.json"
    defaults = json.loads(defaults_path.read_text(encoding="utf-8"))
    recipes = json.loads(recipes_path.read_text(encoding="utf-8"))
    formats = set(defaults.get("formats", {}))
    delivery = defaults.get("delivery")
    if defaults.get("rich") is not True or defaults.get("rich_palette") != "rich-v3":
        fail("rich-v3 is not the default")
    if len(recipes.get("RECIPES", {})) != 37:
        fail("recipe count is not 37")
    if set(recipes.get("DISPLAY_LABELS", {})) != set(recipes.get("RECIPES", {})):
        fail("display labels do not cover all 37 recipes")
    if formats != {"xpan", "univisium", "portrait195", "portrait20"}:
        fail("format set drifted")
    expected_delivery = {
        "rotate_default": True,
        "rotation_degrees_clockwise": 90,
        "rotate_formats": ["xpan", "univisium"],
        "no_rotate_formats": ["portrait195", "portrait20"],
    }
    if delivery != expected_delivery:
        fail(f"delivery config drifted: {delivery!r}")

    cli = (ROOT / "scripts" / "cli.py").read_text(encoding="utf-8")
    pipeline = (ROOT / "scripts" / "pipeline.py").read_text(encoding="utf-8")
    if "default=DELIVERY_ROTATE_DEFAULT" not in cli:
        fail("CLI does not read the delivery default from config")
    if "args.format in DELIVERY_ROTATE_FORMATS" not in pipeline:
        fail("pipeline does not read the rotate format set from config")
    if "getattr(args, \"deliver_rotate\", DELIVERY_ROTATE_DEFAULT)" not in pipeline:
        fail("pipeline fallback does not read the delivery default")

    docs = [
        ROOT / "SKILL.md",
        ROOT / "references" / "user-rules.md",
        ROOT / "references" / "verification.md",
    ]
    required = ("xpan", "univisium", "portrait195", "portrait20", "--no-deliver-rotate")
    stale = ("默认横版，不另旋转", "手机全屏须明确指定")
    for path in docs:
        text = path.read_text(encoding="utf-8").lower()
        missing = [item for item in required if item not in text]
        if missing:
            fail(f"{path.name} misses {missing}")
        if any(item in text for item in stale):
            fail(f"{path.name} contains superseded delivery wording")
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    if "--classic` 只切换旧流程的默认值" not in skill:
        fail("classic/rich precedence is undocumented")
    if "rule-sync-checklist.md" not in skill:
        fail("SKILL.md does not link the synchronization checklist")
    setup = (ROOT / "setup_env.py").read_text(encoding="utf-8")
    if "36-recipe" in setup or "36-recipe" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"):
        fail("setup or current changelog still reports a 36-recipe smoke run")
    print("rule-sync PASS")
    print("manual follow-up: update task memory and the iteration Markdown when changing a rule")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
