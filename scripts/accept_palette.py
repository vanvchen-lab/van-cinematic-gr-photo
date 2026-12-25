"""Paired spatial renders on every in-*.jpg, with optional pre-change module."""
import csv
import sys
from pathlib import Path

import numpy as np
from photo_input import open_photo
from PIL import Image, ImageOps
import cinematic_frame as c


def measure(root, baseline=c):
    paths = sorted(root.glob('in-*.jpg'))
    if not paths:
        raise ValueError("empty batch")
    writer = csv.writer(sys.stdout)
    writer.writerow(['file','recipe','span','rich_span','clip','rich_clip','mae'])
    for path in paths:
        with open_photo(path) as raw:
            raw.draft('RGB',(160,160))
            im = ImageOps.exif_transpose(raw).convert('RGB')
            im.thumbnail((160,160))
        masks = {}
        for name in c.RECIPES:
            def render(module, **kw):
                return np.asarray(module.grade(im,name,masks=masks,**kw),dtype=np.int16)
            a = render(c)
            if baseline is not c:
                np.testing.assert_array_equal(a,render(baseline))
            b = render(c,rich=True)
            if name in c.MONO or name == 'standard':
                np.testing.assert_array_equal(a,b)
            writer.writerow([path.name,name,*[np.ptp(x,axis=2).mean() for x in (a,b)],
                             *[((x==0)|(x==255)).mean() for x in (a,b)],np.abs(a-b).mean()])


if __name__ == '__main__':
    measure(Path(sys.argv[1]))
