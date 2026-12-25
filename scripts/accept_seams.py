"""Offline full-reference regression only. Never score invented scenery."""
import argparse
import contextlib
import io
import math
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from photo_input import open_photo
from PIL import Image, ImageFilter

from cinematic_frame import seams, working_rgb


def cases(ref):
    mid = ref.width // 2
    yield "control", ref.copy()
    for dy in (1, 2, 4):
        shifted = ref.crop((mid, 0, ref.width, ref.height))
        shifted = Image.fromarray(np.asarray(shifted)[np.maximum(0, np.arange(ref.height)-dy)])
        trial = ref.copy()
        trial.paste(shifted, (mid, 0))
        yield f"shift{dy}", trial
    yield "ghost", Image.blend(ref, trial, .5)
    blurred = ref.copy()
    blurred.paste(ref.filter(ImageFilter.GaussianBlur(2)).crop(
        (mid, 0, mid+32, ref.height)), (mid, 0))
    yield "blur", blurred


def check(ref, tool):
    with tempfile.TemporaryDirectory() as folder:
        source, test = (Path(folder)/name for name in ("ref.png", "test.png"))
        ref.save(source)
        scores = {}
        for name, patch in cases(ref):
            patch.save(test)
            value = float(subprocess.check_output([tool, source, test], timeout=30))
            if not math.isfinite(value):
                raise ValueError("invalid score")
            scores[name] = value
            log = io.StringIO()
            with contextlib.redirect_stderr(log):
                seams(patch, 0, patch.width//2)
            if name != "control" and not np.array_equal(np.asarray(ref)[:,:ref.width//2], np.asarray(patch)[:,:ref.width//2]):
                raise ValueError("protected half changed")
            print(f"{name} {value:.5f} warning={'WARNING seam=' in log.getvalue()}")
        if scores["control"] < 99.99 or max(v for k,v in scores.items()
                                             if k != "control") >= scores["control"]:
            raise SystemExit("control or defect separation failed; check texture and tool")
        return scores


def fixture(tool):
    from PIL import ImageDraw
    im = Image.new("RGB", (320,320), (130,170,215))
    draw = ImageDraw.Draw(im)
    draw.line((0,12,319,115), fill="black", width=2)
    draw.rectangle((32,170,280,319), fill="tan")
    for y in range(180,310,24):
        draw.rectangle((60,y,235,y+12), fill="navy")
    scores = check(im, tool)
    if not (scores["shift4"] < scores["shift2"] < scores["shift1"] < 95
            and max(scores["ghost"], scores["blur"]) < 95):
        raise AssertionError(scores)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image")
    parser.add_argument("x", type=int)
    parser.add_argument("y", type=int)
    parser.add_argument("--tool", default=os.getenv("VAN_SSIMULACRA2") or "ssimulacra2")
    args = parser.parse_args()
    with open_photo(args.image) as raw:
        im = working_rgb(raw, parser)
        if not (160 <= args.x <= im.width-160 and 160 <= args.y <= im.height-160):
            parser.error("need 160 px on each side of center")
        check(im.crop((args.x-160,args.y-160,args.x+160,args.y+160)), args.tool)
