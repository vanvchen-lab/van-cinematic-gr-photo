"""Replay the local batch without writing to it. Use the colour/OCIO venv."""
import argparse
import contextlib
import io
import json
from pathlib import Path
import sys

import numpy as np
from photo_input import open_photo
from PIL import Image

import cinematic_frame as c


def check(im, x, width, vertical=False):
    with contextlib.redirect_stderr(io.StringIO()):
        return c.seams(im, x, width, vertical)


def main(folder):
    import colour
    from native_runtime import opencv
    cv2 = opencv()
    cv2.setNumThreads(2)
    samples = []
    parser = argparse.ArgumentParser()
    axes = {axis: ([], dict(control=0, stripe=0, step=0, shift=0)) for axis in "xy"}
    for path in sorted(folder.glob("in-*.jpg")):
        with open_photo(path) as src:
            original = c.working_rgb(src, parser)
        samples.append(np.asarray(original.resize((32, 32), Image.Resampling.BOX)))
        for axis, (rows, counts) in axes.items():
            im = original if axis == "x" else original.transpose(Image.Transpose.TRANSPOSE)
            for i in (1, 2, 3):
                x = im.width*i//4
                if min(x, im.width-x) < 16:
                    raise ValueError(f"{path.name}: need 16 px on each side of {axis}={x}")
                band = np.asarray(im.crop((x-16, 0, x+16, im.height)), float)
                a, b = np.split(band, 2, axis=1)
                _, band_delta, detail, run, jump, _, _, _, severe = c.seam_metrics(a,b)
                rows.append([band_delta, detail, run, jump])
                if severe:
                    counts["control"] += 1
                    print("false rejection",path.name,axis,x)
                stripe = b.copy()
                stripe[:,:2] = 255
                for name, patch in (("shift", b[np.maximum(0,np.arange(im.height)-4)]),
                                    ("step", np.minimum(b+48,255)), ("stripe",stripe)):
                    counts[name] += int(c.seam_metrics(a,patch)[-1])
    if not samples:
        raise SystemExit("no in-*.jpg inputs")
    for axis, (rows, counts) in axes.items():
        print(axis, "natural p95/p99/max",len(rows), np.percentile(rows,[95,99,100],axis=0),counts)
    for p in sorted(folder.glob("*canvas*meta.json")):
        meta = json.loads(p.read_text(encoding="utf-8"))
        for path in folder.glob(p.name.replace("canvas","merged").replace("_meta.json",".*")):
            with Image.open(path) as im:
                photo = c.working_rgb(im, parser)
                if list(photo.size) == meta["canvas"]:
                    vertical = photo.height > meta["original"][1]
                    start = meta["paste_y" if vertical else "paste_x"]
                    print(path.name, check(photo, start, meta["original"][int(vertical)], vertical))
    photo = Image.fromarray(np.vstack(samples))
    print("recipe endpoint_pixels_before after changed DE00_mean p99 max")
    for name in c.RECIPES:
        old, new = [np.asarray(c.grade(photo,name,spatial=False,original_gamut=v))
                    for v in (True,False)]
        mask = (old != new).any(2)
        def lab(data):
            return colour.XYZ_to_Lab(colour.sRGB_to_XYZ(data[mask]/255))
        delta = colour.delta_E(lab(old),lab(new),method="CIE 2000") if mask.any() else [0]
        endpoints = [((v==0)|(v==255)).any(2).sum() for v in (old,new)]
        print(name,*endpoints,mask.sum(),*np.round([np.sum(delta)/mask.size,
              np.percentile(np.r_[delta,np.zeros(mask.size-mask.sum())],99),np.max(delta)],4))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
