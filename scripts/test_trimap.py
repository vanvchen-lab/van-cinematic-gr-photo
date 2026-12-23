"""Constrain model spill at props and gaps without changing verified soft edges."""
if not __debug__:
    raise SystemExit('optimized Python disables assertions')
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image
from test_audit import run
import numpy as np
import subject_colour as sc
with TemporaryDirectory() as tmp:
    src,raw,tri,out=[Path(tmp)/(name+'.png') for name in ('input','mask','correction','result')]
    im=Image.new('RGB',(440,165),(185,84,52))
    im.save(src)
    mask=Image.new('L',im.size,0)
    mask.paste(255,(80,0,200,165))
    mask.paste(115,(200,0,203,165))
    mask.save(raw)
    correction=Image.new('L',im.size,128)
    correction.paste(0,(90,0,110,25))
    correction.paste(255,(205,10,222,25))
    correction.save(tri)
    args=['--recipe','selective','--bar-scale',0,'--no-deliver-rotate','--subject-mask',raw,'--subject-trimap',tri,'--subject-original']
    run(src,out,*args)
    arr=np.asarray(Image.open(out))
    assert np.ptp(arr[18,98])==0 and tuple(arr[18,208])==im.getpixel((0,0))
    assert 0<np.ptp(arr[18,201])<np.ptp(arr[18,208])
    run(src,tri,*args,'--overwrite',fail=True)
    correction.putpixel((0,0),12)
    correction.save(tri)
    run(src,out,*args,'--overwrite',fail=True)
print('trimap PASS')
