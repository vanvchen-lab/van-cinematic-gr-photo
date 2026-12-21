"""Check frequency response separately from the 3D colour transform."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")

import numpy as np
from PIL import Image
import cinematic_frame as c

def render(rgb, name, spatial=True):
    return np.asarray(c.grade(Image.fromarray(rgb), name, spatial=spatial,
                              grain_scale=0, vignette=0), dtype=float)

def stripes(base, delta):
    rgb = np.full((32,64,3), base, np.uint8)
    rgb[:,::2] = np.array(base)+delta
    return rgb

texture = stripes(110, 18)
assert render(texture,'canon_detail').std() > render(texture,'canon_detail',False).std()
noise = stripes(52, [-8,2,7])
def chroma(x):
    return (x[:,:,2]-x[:,:,0]).std()
assert chroma(render(noise,'gr_night')) < chroma(render(noise,'gr_night',False))
for name in c.BRANDS:
    im = Image.fromarray(texture)
    np.testing.assert_array_equal(im, c.grade(im,name,strength=0,grain_scale=0,vignette=0))

from unittest.mock import patch
from matching import rank
sky = Image.new('RGB',(240,120),(58,165,236))
sky.paste((78,144,58),(0,60,240,120))
with patch('matching.person_area',return_value=.45), patch('vision.infer',return_value=[]):
    assert next(iter(rank(sky))) == 'sony_fl'

patches = np.uint8([[[52,104,202],[190,128,100],[124,48,154]]])
for name, index, expected in [
    ('sony_fl',2,[101,32,149]), ('canon_portrait',1,[203,139,110]),
    ('fuji_chrome',0,[43,86,157]), ('fuji_velvia',0,[14,80,213]),
]:
    np.testing.assert_allclose(render(patches,name,False)[0,index],expected,atol=1)
print('rendering PASS')
