"""Near and far blur must not contaminate focused pixels."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import numpy as np
from PIL import Image
from optics import aperture
m=np.zeros((144,300),np.uint8)
m[:,:100]=255
m[:,100:200]=128
m[:,200:]=0
a=np.zeros((144,300,3),np.uint8)
a[:,100:200,0]=255
a[::4,:100,1]=230
a[::4,200:,2]=230
a[70,235]=255
im=Image.fromarray(a)
blur=np.asarray(aperture(im,Image.fromarray(m),6))
assert np.array_equal(blur[:,100:200],a[:,100:200])
assert blur[:,:100,0].max()==0 and blur[:,200:220,0].max()==0
assert blur[:,:95,1].std()<a[:,:95,1].std()/3
assert blur[:,205:230,2].std()<a[:,205:230,2].std()/3
assert blur[70,232,0]>0 and blur[70,244,0]==0
print("optics PASS")

from tempfile import TemporaryDirectory
from pathlib import Path
from test_audit import run
import cinematic_frame as c
with TemporaryDirectory() as folder:
    src,mask,dest=[Path(folder)/(n+'.png') for n in ('src','map','out')]
    im.save(src)
    Image.fromarray(m).save(mask)
    opts=['--depth-map',mask,'--fit','pad','--bar-scale',0,'--recipe','canon_portrait','--no-deliver-rotate']
    # The CLI defaults to rich. The embedded grade API defaults to ordinary colour.
    for options,rich in (((),True),(("--rich",),True),(("--no-rich",),False)):
        run(src,dest,*opts,*options,"--overwrite")
        with Image.open(dest) as im2:
            z=(im2.width-im.width)//2
            expected=c.grade(im,'canon_portrait',depth_map=Image.fromarray(m),rich=rich)
            np.testing.assert_array_equal(np.asarray(im2)[:,z:z+im.width],expected)
    run(src,mask,*opts,'--overwrite',fail=True)
    run(src,dest,*opts,'--focus-mask',mask,'--overwrite',fail=True)
print('depth CLI PASS')
# Keep focus when a vivid outfit would otherwise trigger selective.
from unittest.mock import patch
with patch('vision.infer',return_value=[(90,12,157,80)]),patch('matching.person_area',return_value=.5),patch('subject_colour.load_mask',side_effect=AssertionError('ignored optics')):
    portrait=Image.new("RGB",im.size,(120,120,120))
    portrait.paste((220,60,60),(80,5,210,140))
    choices=c.recommend(portrait,None,{},depth_map=Image.fromarray(m))
    assert 'selective' not in choices
