"""Replay the local batch without writing to it. Use the colour/OCIO venv."""
import contextlib
import io
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image

import cinematic_frame as c


def check(im, x, width):
    with contextlib.redirect_stderr(io.StringIO()):
        return c.seams(im, x, width)


def main(folder):
    import colour
    import cv2
    cv2.setNumThreads(2)
    samples, rows = [], []
    counts = dict(control=0, stripe=0, step=0, shift=0)
    for path in sorted(folder.glob("in-*.jpg")):
        with Image.open(path) as src:
            im = src.convert("RGB")
        samples.append(np.asarray(im.resize((32, 32), Image.Resampling.BOX)))
        for i in (1, 2, 3):
            x = im.width*i//4
            band = im.crop((x-160, 0, x+160, im.height))
            a, b = np.split(np.asarray(band, float)[:,144:176], 2, axis=1)
            def sharp(z):
                return sum(abs(np.diff(z, axis=j)).mean() for j in (0, 1))
            rows.append([abs(a.mean(1)-b.mean(1)).mean(), abs(sharp(a)-sharp(b)),
                         c.seam_run(a,b), np.median(abs(a[:,-1]-b[:,0]).mean(1))])
            counts["control"] += check(band,0,160) == "rework"
            right = np.asarray(band)[:,160:].astype(int)
            for name, patch in (("shift", right[np.maximum(0,np.arange(im.height)-4)]),
                                ("step", np.minimum(right+48,255))):
                band.paste(Image.fromarray(patch.astype("uint8")), (160,0))
                counts[name] += check(band,0,160) == "rework"
            band.paste(Image.fromarray(right.astype("uint8")), (160,0))
            band.paste("white",(160,0,162,im.height))
            counts["stripe"] += check(band,0,160) == "rework"
    print("natural p95/p99/max",len(rows), np.percentile(rows,[95,99,100],axis=0),counts)
    for p in sorted(folder.glob("*canvas*meta.json")):
        meta = json.loads(p.read_text())
        for path in folder.glob(p.name.replace("canvas","merged").replace("_meta.json",".*")):
            with Image.open(path) as im:
                if list(im.size) == meta["canvas"]:
                    print(path.name, check(im, meta["paste_x"],meta["original"][0]))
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
