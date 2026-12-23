"""Correct selected background or subject patches without global mask erosion."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image,ImageDraw
import numpy as np
from test_audit import run
import subject_colour as sc

im=Image.new('RGB',(440,165),(210,94,103))
ImageDraw.Draw(im).rectangle((111,0,240,164),fill=(200,156,129))
mask=Image.new('L',im.size)
mask.paste(255,(90,0,216,165))
with TemporaryDirectory() as tmp:
    src,m,a=[Path(tmp)/(n+'.png') for n in ('src','mask','result')]
    im.save(src)
    mask.save(m)
    opts=('--recipe','selective','--subject-mask',m,'--bar-scale',0,'--no-deliver-rotate')
    run(src,a,*opts,'--gray-point',100,72,36,'--colour-point',221,72,42,'--subject-original')
    z=np.asarray(Image.open(a))
    assert np.ptp(z[72,100])==0 and np.ptp(z[72,245])==0
    assert tuple(z[72,115])==(200,156,129) and tuple(z[72,235])==(200,156,129)
    assert np.ptp(z[8,100])>0 and np.ptp(z[8,221])==0
    run(src,a,*opts,'--gray-point',440,72,15,'--overwrite',fail=True)
    run(src,a,*opts,'--gray-point',80,72,-1,'--overwrite',fail=True)
    run(src,a,'--colour-point',220,72,20,'--overwrite',fail=True)
print("refinement PASS")
