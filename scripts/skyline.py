"""Locate isolated vertical features rising into a relatively uniform sky."""
import numpy as np
from PIL import Image,ImageFilter


def crown(im):
    """A conservative top guard for masts and spires. No semantic labels."""
    thumb=im.copy()
    thumb.thumbnail((384,384),Image.Resampling.BOX)
    w,h=thumb.size
    if min(w,h)<64:
        return None
    a=np.asarray(thumb.filter(ImageFilter.GaussianBlur(.8)),np.float32)
    center=np.median(a,axis=1)
    # Only trust rows with a broad, light or cool field on both sides.
    error=np.abs(a-center[:,None,:]).mean(axis=2)
    quiet=(error<18).mean(axis=1)>.62
    lit=(center.mean(axis=1)>120)|((center[:,2]>center[:,0]+15)&(center[:,2]>90))
    clear=quiet&lit
    if clear[:h//5].mean()<.65:
        return None
    # Keep vertical overlap across small gaps in a roof or a flag.
    hot=(error>34)&clear[:,None]
    hot[round(.65*h):]=False
    if not hot.any():
        return None
    from native_runtime import opencv
    cv2 = opencv()
    gap=max(2,round(.018*h))
    joined=cv2.morphologyEx(hot.astype('uint8'),cv2.MORPH_CLOSE,
                            np.ones((gap,3),np.uint8))
    _,_,stats,_=cv2.connectedComponentsWithStats(joined,8)
    for l,t,dx,dy,area in sorted(stats[1:].tolist(),key=lambda z:z[1]):
        if not (t>0 and .04*w<l and l+dx<.96*w and 2<=dx<.21*w and
                dy>.095*h and dy>1.18*dx and t<.42*h and area>.2*dy*dx):
            continue
        start=max(0,t-round(.045*h))
        end=min(h,t+dy)
        return (l*im.width//w,start*im.height//h,
                (l+dx)*im.width//w,end*im.height//h)
    return None
