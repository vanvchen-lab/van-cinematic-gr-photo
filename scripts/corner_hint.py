"""Advisory corner coordinates in the corrected source, never a removal mask."""
import numpy as np
from PIL import Image, ImageFilter


def corners(im):
    w,h=im.size
    if min(w,h)<120:
        return []
    dx,dy=round(.25*w),round(.15*h)
    hits=[]
    for x in (0,w-dx):
        for y in (0,h-dy):
            box=(x,y,x+dx,y+dy)
            tile=im.crop(box).convert("L")
            tile.thumbnail((400,200),Image.Resampling.LANCZOS)
            detail=np.asarray(tile,dtype=np.int16)-np.asarray(tile.filter(ImageFilter.GaussianBlur(2)))
            # Sparse repeated strokes concentrated on a narrow horizontal line.
            for sign in (1,-1):
                ink=sign*detail>32
                runs=(ink[:,1:] & ~ink[:,:-1]).sum(axis=1)
                active=runs>=5
                if (active.sum()>=3 and active.mean()<.45 and
                        ink[active].sum()>.6*ink.sum() and ink[active].any(0).mean()>.12):
                    hits.append(box)
                    break
    return hits
