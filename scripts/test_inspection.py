"""Reject residual marks and unrelated edits. Detect discontinuous extension patterns."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
from PIL import Image,ImageDraw
import numpy as np
from inspection import inspect_repair, boundary_flags
clean=Image.new('RGB',(320,160),(70,96,110))
mark=Image.new('L',clean.size)
draw=ImageDraw.Draw(mark)
draw.text((12,64),'PHOTO 123',fill=255)
mark=mark.point(lambda x:255 if x>50 else 0)
before=clean.copy()
before.paste('white',(0,0,*clean.size),mark)
assert inspect_repair(before,clean,mark)['outside']==0
for kind in ('unchanged','unrelated','residual'):
    bad=clean.copy()
    if kind=='unchanged':bad=before
    elif kind=='unrelated':bad.putpixel((0,0),(0,0,1))
    else:bad.paste('white',(0,0,50,160),mark.crop((0,0,50,160)))
    try:inspect_repair(before,bad,mark)
    except ValueError:pass
    else:raise AssertionError(kind)
rng=np.random.default_rng(7)
a=rng.integers(0,256,(320,96,3),dtype=np.uint8)
assert 'repeat' in boundary_flags(Image.fromarray(np.hstack((a,a))),96,96)
assert 'mirror' in boundary_flags(Image.fromarray(np.hstack((a,a[:,::-1]))),96,96)
assert not boundary_flags(Image.fromarray(np.hstack((a,np.roll(a,60,axis=0)))),96,96)
assert 'light' in boundary_flags(Image.fromarray(np.hstack((a//2,a//2+60))),96,96)
print('inspection PASS')
