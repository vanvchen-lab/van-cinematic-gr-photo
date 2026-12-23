if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import hashlib
import json
import cinematic_frame as c
from matching import rank, PROFILES
from PIL import Image
import numpy as np

assert list(c.RECIPES)[:21] == "positive negative bleach golden bluehour neon portrait alpine window mono hardmono cross retro flash standard vivid softmono hicontrast hdrtone cinema_yellow cinema_green".split()
assert set(PROFILES) == set(c.RECIPES)
assert set(c.PHOTO_RECIPES) == set(c.preview_font()[1]) == set(PROFILES) | {"selective"}
assert len(PROFILES) == 37

from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from test_audit import run

root = Path(__file__).resolve().parent
original = (root/"original21.sha256").read_text(encoding="utf-8").splitlines()
assert len(original) == 21
baseline = (root/"original37-legacy-20261223.sha256").read_text(encoding="utf-8").splitlines()
assert len(baseline) == 37
assert {line.split(maxsplit=1)[1] for line in original} <= {line.split(maxsplit=1)[1] for line in baseline}
import bake_luts
with TemporaryDirectory() as tmp, patch.object(bake_luts, "OUT", Path(tmp)):
    bake_luts.bake(original_gamut=True)
    for line in baseline:
        digest, path = line.split()
        assert hashlib.sha256((Path(tmp)/Path(path).name).read_bytes()).hexdigest() == digest, path
luts = root.parent/"luts"
manifest = json.loads((luts/"manifest.json").read_text(encoding="utf-8"))
assert set(manifest["profiles"]) == {f"van-{name}.cube" for name in c.RECIPES}
assert len({hashlib.sha256((luts/path).read_bytes().split(b"\n", 1)[1]).digest()
            for path in manifest["profiles"]}) == len(c.RECIPES)


def check(im, expected):
    scores = rank(im)
    assert set(scores) == set(c.RECIPES)
    assert next(iter(scores)) == expected, list(scores)[:3]
    assert all(0 <= v <= 100 for v in scores.values())

dark = Image.new("RGB", (240,120), (22,23,27))
dark.paste((90,90,92),(96,15,145,100))
with patch("matching.person_area", return_value=.38), patch("vision.infer", return_value=[]):
    check(Image.new("RGB", dark.size, (134,118,111)), "canon_portrait")

with patch("vision.infer", side_effect=FileNotFoundError), patch("matching.person_area", side_effect=ImportError):
    check(dark, "gr_night")
    neon = dark.copy()
    neon.paste((240,30,236),(30,10,90,90))
    check(neon, "neon")
    field = Image.new("RGB", dark.size, (78,144,58))
    field.paste((58,165,236),(0,0,240,60))
    check(field, "sony_fl")
    check(Image.new("RGB", dark.size, (230,153,82)), "golden")
with patch("vision.infer", return_value=[(10,10,80,90)]):
    check(Image.new("RGB", dark.size, (134,118,111)), "canon_portrait")
    check(Image.new("RGB", dark.size, (200,190,170)), "sony_sh")
    check(neon, "flash")

with TemporaryDirectory() as tmp:
    src, sheet, auto, manual = [Path(tmp)/(k+".png") for k in ("in","sheet","auto","manual")]
    neon.save(src)
    log = run(src, sheet, "--mode", "preview", "--strength",1,"--grain",1)
    name = log.split("recommended=")[1].split()[0]
    assert "recipe="+name in run(src, auto, "--recipe", "auto", "--strength",1,"--grain",1)
    run(src, manual, "--recipe", name)
    np.testing.assert_array_equal(Image.open(auto), Image.open(manual))
print("brands PASS")

# Default soft gamut is a separate contract from original35.sha256.
with TemporaryDirectory() as tmp, patch.object(bake_luts, "OUT", Path(tmp)):
    bake_luts.bake()
    fresh = json.loads((Path(tmp)/"manifest.json").read_text(encoding="utf-8"))
    assert fresh.pop("generation")
    assert fresh == {k:v for k,v in manifest.items() if k != "generation"}
    for name in manifest["profiles"]:
        assert (Path(tmp)/name).read_bytes() == (luts/name).read_bytes(), name
print("default LUTs + manifest PASS")
