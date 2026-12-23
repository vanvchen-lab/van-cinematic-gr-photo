"""Style, neutrality, mask integrity and explicit override in real CLI."""
if not __debug__:
    raise SystemExit('optimized Python disables assertions')
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import numpy as np
from PIL import Image
import cinematic_frame as c
from test_audit import run

im=Image.new('RGB',(440,165),(126,129,131))
im.paste((231,45,26),(100,0,272,165))
im.paste((112,73,55),(125,6,205,63))
mask=Image.new('L',im.size)
mask.paste(255,(100,0,272,165))
mask.paste(128,(99,0,100,165))
colors=[]
for style in ('original','natural','street','cinema','editorial'):
    out=np.asarray(c.grade(im,'selective',subject_mask=mask,subject_style=style))
    assert not np.ptp(out[:,:99],axis=-1).any()
    assert 60 < np.ptp(out[111,120]) <= 205
    colors.append(out.tobytes())
assert len(set(colors))==5
with patch('vision.infer',return_value=[(125,6,205,63)]),patch('matching.person_area',return_value=.4):
    with patch('subject_colour.person_mask',return_value=mask):
        assert next(iter(c.recommend(im,None,{})))=='selective'
    hole=mask.copy()
    hole.paste(0,(120,0,212,72))
    with patch('subject_colour.person_mask',return_value=hole):
        assert 'selective' not in c.recommend(im,None,{})
        assert next(iter(c.recommend(im,None,{},hole)))=='selective'
    with TemporaryDirectory() as tmp:
        src,m,a,b=[Path(tmp)/(name+'.png') for name in ('photo','mask','out','sheet')]
        im.save(src)
        mask.save(m)
        opts=['--subject-mask',m,'--subject-style','cinema','--no-deliver-rotate']
        run(src,a,*opts,'--recipe','auto','--bar-scale',0)
        run(src,b,*opts,'--mode','preview','--grid','none')
        assert Image.open(a).tobytes()==colors[3]
        assert Image.open(b).crop((440,3464,880,3629)).tobytes()==colors[3]
        run(src,a,*opts,'--recipe','auto','--subject-original','--overwrite',fail=True)
print('harmony PASS')
