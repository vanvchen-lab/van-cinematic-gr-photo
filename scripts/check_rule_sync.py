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
    from recipes import PHOTO_RECIPES, RECIPES
    if len(RECIPES)!=37 or len(PHOTO_RECIPES)!=38 or "selective" not in PHOTO_RECIPES:
        fail("preview inventory drift")
    for filename in ("user-rules.md","subject-colour.md","workflow.md"):
        text = (ROOT/"references"/filename).read_text(encoding="utf-8")
        if "第 37 款 `selective`" in text or "最多 37 款配方" in text or "39 个槽位" not in text:
            fail("preview slots drift in "+filename)
    formats = set(defaults.get("formats", {}))
    delivery = defaults.get("delivery")
    if defaults.get("rich") is not True or defaults.get("rich_palette") != "rich-v3":
        fail("rich-v3 is not the default")
    if defaults.get("film_grit_portrait") != "body_only":
        fail("film_grit must use body_only by default")
    import inspect
    from grading import grade
    if inspect.signature(grade).parameters["film_portrait"].default != "body_only":
        fail("film_grit runtime portrait default drifted")
    body_rule = "固定配方、强度、取景、种子和身体手部证据时，`film_grit` 默认 `body_only`，增删脸框不得改变调色或颗粒。"
    for filename in ("SKILL.md","references/quality-control.md","references/verification.md",
                     "references/rule-sync-checklist.md","references/scene-grading.md"):
        text = (ROOT/filename).read_text(encoding="utf-8")
        if body_rule not in text or any(old in text for old in (
                "脸部只限制新增色偏","脸、下颌和颈部之间让粗团逐渐恢复",
                "默认使用 `body_face`","默认开启脸部独立保护")):
            fail(f"body_only rules disagree in {filename}")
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
    workflow = (ROOT / "scripts" / "workflow.py").read_text(encoding="utf-8")
    framing = (ROOT / "scripts" / "framing.py").read_text(encoding="utf-8")
    shared = (ROOT / "scripts" / "photo_config.py").read_text(encoding="utf-8")
    if "args.format in DELIVERY_ROTATE_FORMATS" not in shared:
        fail("shared rotation does not use the configured formats")
    if 'getattr(args, "deliver_rotate", DELIVERY_ROTATE_DEFAULT)' not in shared:
        fail("missing the configured rotation fallback")
    if "rotate(-DELIVERY_ROTATION_DEGREES, expand=True)" not in pipeline:
        fail("delivery does not apply configured clockwise rotation")
    for name, source in (("preflight", workflow), ("render", pipeline)):
        if any(expr not in source for expr in ("rotate_delivery(args)", "presentation_scale(args)")):
            fail(name + " bypasses shared delivery settings")
    if "border_pixels(" not in workflow or "border_pixels(" not in framing:
        fail("expansion and frame do not share the border calculation")
    from types import SimpleNamespace
    from photo_config import rotate_delivery, presentation_scale, border_pixels
    for fmt in formats:
        for presentation, scale in (("landscape", 0.25), ("phone", 1.0)):
            args = SimpleNamespace(format=fmt, presentation=presentation, bar_scale=None)
            for enabled in (None, False, True):
                if enabled is not None:
                    args.deliver_rotate = enabled
                if rotate_delivery(args) != (enabled is not False and fmt in ("xpan", "univisium")):
                    fail(f"rotation drifted for {args!r}")
            if presentation_scale(args) != scale:
                fail("presentation scale drifted")
            args.bar_scale = 0.0
            if presentation_scale(args) != 0:
                fail("bar override ignored")
    if (border_pixels((2660, 1000), "xpan", .25) != (0, 62) or
            border_pixels((2660, 1000), "xpan", 1) != (0, 249)):
        fail("XPan borders drifted")

    expected_overlay = dict(default="clean_first", remove=["platform","nickname","icon"],
                            exclude=["sign","scene","subtitle"], preserve_composition=True,
                            keep_on_request=True)
    if defaults.get("overlay") != expected_overlay:
        fail("overlay policy drifted")
    from clean_overlay import action
    for kind in expected_overlay["remove"]:
        if action(kind) != "clean_first" or action(kind,True) != "keep":
            fail("overlay cleanup order or explicit keep drifted")
    if any(action(k)!="keep" for k in expected_overlay["exclude"]+["none"]):
        fail("real lettering must remain untouched")
    overlay_rule = "原片带平台水印、昵称或小图标，默认先局部清理并保留构图，再调色或扩图。只有用户明确要求保留时才保留。真实招牌、场景文字和字幕不属于水印。"
    for name in ("SKILL.md","references/user-rules.md","references/repair-checks.md",
                 "references/quality-control.md","references/rule-sync-checklist.md"):
        doc=(ROOT/name).read_text(encoding="utf-8")
        if overlay_rule not in doc or any(t in doc for t in (
                "若用户要求去水印","用户要求去水印时","原片已带字时按用户要求处理",
                "仅应用户要求去水印","默认保留平台水印")):
            fail(name+" overlay rules disagree")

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
