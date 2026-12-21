import numpy as np
import sys
from PIL import Image
from decision import clipped_tiles
from photo_config import QUALITY


def tone_review(source, graded, name):
    """Report extra near-black or near-white area, excluding all padding."""
    def counts(image):
        hist = image.convert("L").histogram()
        return sum(hist[:QUALITY["shadow_stop"]]), sum(hist[QUALITY["highlight_start"]:])
    before, after = counts(source), counts(graded)
    total = source.width * source.height
    review = False
    for label, old, new in zip(("shadow", "highlight"), before, after):
        if (new - old) * 100 >= total * QUALITY["tone_growth_percent"]:
            review = True
            print(f"WARNING tone={label} recipe={name} before={old/total:.2%} "
                  f"after={new/total:.2%} manual review", file=sys.stderr)
    lum,channel = clipped_tiles(source,graded)
    if lum >= QUALITY["local_tone"] or channel >= QUALITY["local_channel"]:
        review = True
        print(f"WARNING local_clip recipe={name} tone={lum:.2%} channel={channel:.2%}",file=sys.stderr)
    return review


def verify(path, im, x, top=0):
    count = maximum = 0
    with Image.open(path) as saved:
        if saved.mode != "RGB" or "transparency" in saved.info:
            raise ValueError("expected opaque RGB without tRNS")
        for y in range(0, im.height, 128):
            end = min(y + 128, im.height)
            patch = saved.crop((x, top+y, x + im.width, top+end))
            ref = im.crop((0, y, im.width, end))
            diff = abs(np.asarray(patch, np.int16) - np.asarray(ref))
            count += np.any(diff, axis=2).sum()
            maximum = max(maximum, diff.max())
    print(f"changed_pixels={count} max_delta={maximum}")
    if count:
        raise ValueError("original region changed")
