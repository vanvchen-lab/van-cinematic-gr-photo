if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import numpy as np
from PIL import Image
import cinematic_frame as c
from matching import PROFILES

assert list(c.RECIPES)[-1] == "film_grit" and "print400" in PROFILES and "film_grit" in PROFILES
ramp = np.tile(np.arange(256,dtype=np.uint8),(32,1))
im = Image.fromarray(ramp).convert("RGB")
def render(name, **kw):
    return np.asarray(c.grade(im,name,grain_scale=0,vignette=0,**kw),float)
a = render("print400")
assert np.abs(a-render("retro")).mean()>5
assert np.min(np.diff(a.mean(2),axis=1)) >= -1
flat = np.full((80,16,3),100.)
assert c.flat_step(flat,flat+7)
assert not c.flat_step(flat,flat)
assert not c.flat_step(flat+np.arange(16)[None,:,None],flat+16+np.arange(16)[None,:,None])
for key in ("gr_snap","canon_detail","fuji_chrome","sony_fl"):
    assert np.mean(render(key,drc=1)[:,10:50]) > np.mean(render(key)[:,10:50])

import vision
report = {}
vision.choose(Image.new('RGB',(200,200)),2,[(0,50,80,150)],report=report)
assert 'tight' in report['reasons']
assert c.compose(im,2.66,'crop',1,.5,.5)[0].size == (1,1)
from unittest.mock import patch
from matching import rank
shade = np.repeat(np.array([30,45,80,140,185],np.uint8),24)
with patch('vision.infer', return_value=[]), patch('matching.person_area',return_value=0):
    assert next(iter(rank(Image.fromarray(np.tile(shade,(90,1))).convert('RGB')))) != 'hicontrast'

# Sustained warm opening below cool sky overrides a faceless foreground.
sky = Image.new("RGB",(120,90),(27,27,27))
sky.paste((85,142,195),(0,0,120,24))
sky.paste((220,180,140),(15,25,35,30))
with patch('vision.infer',return_value=[]),patch('matching.person_area',return_value=.45):
    assert next(iter(rank(sky))) == 'bluehour'
with patch('vision.infer',return_value=[(10,10,45,45)]),patch('matching.person_area',return_value=.45):
    assert next(iter(rank(sky))) in ('portrait','flash','canon_portrait','sony_sh')
