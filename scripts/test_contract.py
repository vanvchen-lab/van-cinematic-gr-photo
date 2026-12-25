"""Guard the public command, config, reference links and user instructions."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")

import hashlib
import re
import sys
from pathlib import Path
from unittest.mock import patch

import cinematic_frame as frame
import photo_config as config
import vision
from recipes import DISPLAY_LABELS

root = Path(__file__).resolve().parents[1]
rules = (root / "references/user-rules.md").read_text(encoding="utf-8")
# User explicitly added 2026-12-25 HEIF and resolution-aware texture rules.
# Pin both the original immutable prefix and the complete superseding rules.
prior_rules, boundary, addition = rules.partition("\n## 2026-12-25 · 用户明确的空间质感规则")
assert boundary and addition
assert hashlib.sha256(prior_rules.encode()).hexdigest() == "fee531a496efc7d75ce9a0249f6c036b523084a4c3c8e1eea789c4f6467b2bb8"
# User explicitly superseded the aesthetic skin rule and instructed continued blind verification on 2026-12-25 afternoon. Preserve the entire prior document, and pin the new append-only state.
old_rules, afternoon, added = rules.partition("\n## 2026-12-25 · 午后新增用户审美与迭代规则")
assert afternoon and added
assert hashlib.sha256(old_rules.encode()).hexdigest() == "617f5ba321329d31db5b3f008fbc19ab88a0ddc68b7e938dbb2ca55fd21579c9"
assert hashlib.sha256(rules.encode()).hexdigest() == "b164741ec773db41c1a69a8a20e70535906b4fdcab845f782cfbdee7dbaa350b"
for path in [root / "SKILL.md", *(root / "references").glob("*.md")]:
    for link in re.findall(r'\]\(([^ )]+\.md)\)', path.read_text(encoding="utf-8")):
        if "://" not in link:
            assert (path.parent / link).is_file(), (path, link)
assert len(frame.RECIPES) == 37 and frame.PHOTO_RECIPES == (*frame.RECIPES, "selective")
assert config.DEFAULTS["rich"] is True and config.RICH_PALETTE == "rich-v3"
assert config.DELIVERY_ROTATE_DEFAULT is True
assert config.DELIVERY_ROTATION_DEGREES == 90
assert config.DELIVERY_ROTATE_FORMATS == ("xpan", "univisium")
assert config.DELIVERY_NO_ROTATE_FORMATS == ("portrait195", "portrait20")
assert set(DISPLAY_LABELS) == set(frame.RECIPES)
assert set(frame.preview_font()[1]) == set(frame.PHOTO_RECIPES)
assert set(frame.FORMATS) == {"xpan", "univisium", "portrait195", "portrait20"}
assert len(frame.BRANDS) == 15 and frame.BRANDS.keys() <= frame.RECIPES.keys()
assert set(vision.FILES.values()) <= {row[0] for row in config.MODELS["download"]}
assert frame.recipe_table() in (root / "references/scene-grading.md").read_text(encoding="utf-8")


def options(*argv):
    with patch.object(sys, "argv", ["frame", "in.jpg", "-o", "out.png", *argv]), patch("cli.publish") as send:
        frame.main()
        return send.call_args.args[0]


for mode in ("frame", "preview"):
    args = options("--mode", mode, "--format=xpan", "--width", "480")
    assert args.studio and args.smart_crop and args.require_protection and args.auto_strength
    assert args.recipe == "auto"
    assert args.rich and not options("--mode", mode, "--no-rich").rich
for old_mode in ("--classic", "--legacy", "--original-gamut"):
    assert not options(old_mode).rich
assert options("--classic", "--rich").rich
assert options("--seam-meta", "merge.json").rich
assert not options("--classic").smart_crop
assert not options("--fit", "pad").smart_crop
assert not options("--focal-x", "0.4").smart_crop
assert not options("--mode", "outpaint-canvas").smart_crop
assert not options("--seam-meta", "merge.json").smart_crop
assert options("--studio", "--recipe", "positive").require_protection
assert options("--studio", "--recipe", "selective").subject_mask == Path("auto")
print("contract PASS")

for group in ("portrait","landscape"):
    auto=options("--auto-frame",group)
    assert auto.studio and auto.auto_strength and auto.require_protection
for flags in (("--format","xpan"),("--bar-scale","1"),("--classic",),("--fit","pad")):
    with patch("sys.stderr"):
        try:
            options("--auto-frame","landscape",*flags)
        except SystemExit as exc:
            assert exc.code==2
        else:
            raise AssertionError(flags)
print("orientation contract PASS")
