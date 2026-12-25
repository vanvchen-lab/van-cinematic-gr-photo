"""Verify reciprocal 2:1 and 1:2 framing without detector variability."""
from collections import Counter
from pathlib import Path
from statistics import median
import sys

import argparse
from photo_input import open_photo
from PIL import Image
from cinematic_frame import working_rgb
import vision


def main(root):
    parser = argparse.ArgumentParser()
    counts = Counter()
    retained = []
    for path in sorted(root.glob("in-*.jpg")):
        with open_photo(path) as src:
            image = working_rgb(src, parser)
        report, transposed = {}, {}
        left, top, right, bottom = vision.choose(image, 2, [], report=report)
        rotated = image.transpose(Image.Transpose.TRANSPOSE)
        box = vision.choose(rotated, .5, [], report=transposed)
        assert box == (top, left, bottom, right), (path, box)
        assert 0 <= left < right <= image.width and 0 <= top < bottom <= image.height, path
        assert 0 <= report["retained"] <= 1 and report["review"] == bool(report["reasons"]), path
        axis = {"x": "y", "y": "x", None: None}[report["axis"]]
        assert transposed == dict(report, axis=axis), (path, report, transposed)
        counts.update(report["reasons"])
        counts["review"] += report["review"]
        counts["layered"] += len(report["bands"]) > 1
        retained.append(report["retained"])
    if not retained:
        raise SystemExit("no in-*.jpg inputs")
    print(f"transpose PASS n={len(retained)} median={median(retained):.5f}", dict(counts))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("optimized Python disables assertions")
    main(Path(sys.argv[1]))
