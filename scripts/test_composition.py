"""Global composition regression cases."""
import numpy as np
from PIL import Image
import vision
from matching import rank

if not __debug__:
    raise SystemExit("optimized Python disables assertions")
a = np.zeros((400,400,3), dtype=np.uint8)
a[:120] = (155,195,235)
a[120:280] = (88,90,90)
a[280:] = (55,75,30)
a[210:260,165:235] = (230,60,10)
im = Image.fromarray(a)
report = {}
box = vision.choose(im, 2, [], report=report)
assert box[1] < 120 and box[3] > 280, (box, report)
assert report['axis'] == 'y' and len(report['bands']) >= 3
assert vision.choose(im.transpose(Image.Transpose.TRANSPOSE), .5, [])[0] == box[1]
assert vision.choose(im, 2, [(0,0,10,10)], report=report)[1] == 0
assert report['review'] and report['suggest'] == 'pad/outpaint'
assert vision.choose(im, 1, [], report=report) == (0,0,400,400)
assert report['retained'] == 1 and not report['review']
assert len(rank(im)) == 36

# CLI must rank the selected, ungraded crop and apply that exact recipe.
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from test_audit import run
import json

with TemporaryDirectory() as tmp, patch.object(vision, "detect", return_value={k: __import__("vision").Detection("ok", []) for k in ("face","hand")}):
    src, auto, manual = [Path(tmp)/f"{name}.png" for name in ("src", "auto", "manual")]
    im.save(src)
    opts = ["--format", "univisium", "--smart-crop", "--grain", 0]
    expected = next(iter(rank(im.crop(box))))
    log = run(src, auto, *opts, "--recipe", "auto")
    diag = json.loads(log.split("composition=")[1].splitlines()[0])
    assert diag["bands"][0][2] == 120-box[1]
    assert f"recipe={expected}" in log
    run(src, manual, *opts, "--recipe", expected)
    assert auto.read_bytes() == manual.read_bytes()
print("composition PASS")
