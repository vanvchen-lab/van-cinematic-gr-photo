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
# Test historical stages independently before the new palette transform.
# The new print layer sits after all historical checkpoints below.
# Isolate it exactly like signature; never relax any historical RGB anchor.
# The integrated current transform is covered by test_chromatic_print and LUT rebake.
with patch("grading.tone_identity",side_effect=lambda key,rgb,luma,skin,tone,pigment,face=None:tone), \
     patch("grading.material_recovery",side_effect=lambda key,src,developed,luma,skin,face=None:developed), \
     patch("grading.signature",side_effect=lambda key,rgb,luma,skin,tone,chroma:(tone,chroma)), \
     patch("grading.separate_dyes",side_effect=lambda key,rgb,luma,skin,tone,pigment,rich,face=None,return_room=False: (pigment,None) if return_room else pigment):
    for name, index, expected in [
        ('sony_fl',2,[101,32,149]), ('canon_portrait',1,[203,139,110]),
        ('fuji_chrome',0,[43,86,157]), ('fuji_velvia',0,[14,80,213]),
    ]:
        # Keep the historical colour checks on the input to the new response.
        with patch("grading.respond",side_effect=lambda key,rgb,luma,skin,tone,chroma,mono:(tone,chroma)):
            np.testing.assert_allclose(render(patches,name,False)[0,index],expected,atol=1)

    # Pin the pre-print response separately from the installed print stage.
    with patch("colour_response.print_response",side_effect=lambda name,rgb,luma,tone,chroma,*args:(tone,chroma)):
        for name,index,expected in [
            ('sony_fl',2,[103,34,151]), ('canon_portrait',1,[209,144,119]),
            ('fuji_chrome',0,[39,81,153]), ('fuji_velvia',0,[19,74,185]),
            ('positive',0,[28,97,205]), ('negative',1,[197,131,96]),
        ]:
            np.testing.assert_allclose(render(patches,name,False)[0,index],expected,atol=1)

    # Reference values measured on the unmodified installation.
    for name,index,expected in [
        ('sony_fl',2,[104,35,152]), ('canon_portrait',1,[213,148,123]),
        ('fuji_chrome',0,[38,79,148]), ('fuji_velvia',0,[19,73,182]),
        ('positive',0,[24,94,203]), ('negative',1,[197,131,96]),
    ]:
        np.testing.assert_allclose(render(patches,name,False)[0,index],expected,atol=1)

# Actual, complete current-stage outputs after the new independently
# reviewed chromatic and density response. Historic anchors above are
# unchanged; these pins catch accidental omission of either new layer.
# Measured on fixed synthetic inputs in both print modes, not on training photos.
current_anchors = {
    'sony_fl': ([[10,83,183],[193,129,102],[73,32,149]], [[19,86,197],[193,129,102],[85,31,144]]),
    'canon_portrait': ([[74,99,228],[223,152,123],[154,47,173]], [[69,118,226],[223,152,123],[158,65,192]]),
    'fuji_chrome': ([[4,87,116],[192,127,102],[44,28,112]], [[7,87,140],[192,127,102],[67,27,150]]),
    'fuji_velvia': ([[8,54,182],[199,127,95],[82,13,104]], [[7,62,179],[199,127,94],[79,16,105]]),
    'positive': ([[27,102,186],[202,132,98],[93,31,160]], [[42,107,215],[203,131,98],[109,35,164]]),
    'negative': ([[33,99,186],[199,133,99],[115,50,160]], [[49,114,220],[199,133,99],[142,64,189]]),
    'golden': ([[14,71,198],[202,127,88],[98,16,156]], [[30,81,200],[202,127,88],[107,23,152]]),
    'canon_land': ([[29,80,204],[203,133,100],[98,32,131]], [[36,90,207],[204,133,100],[105,36,139]]),
    'standard': (patches[0],patches[0]),
    'film_grit': ([[33,60,82],[132,78,52],[75,33,89]], [[18,62,116],[132,78,52],[77,32,93]]),
    'mono': ([[72]*3,[141]*3,[45]*3],)*2,
    'softmono': ([[99]*3,[136]*3,[74]*3],)*2,
    'hardmono': ([[46]*3,[127]*3,[25]*3],)*2,
    'hicontrast': ([[79]*3,[146]*3,[36]*3],)*2,
}
for name,expected in current_anchors.items():
    for rich,swatches in zip((False,True), expected):
        actual=np.asarray(c.grade(Image.fromarray(patches),name,
                         spatial=False,grain_scale=0,vignette=0,rich=rich))[0]
        np.testing.assert_allclose(actual,swatches,atol=1,err_msg=(name,'rich' if rich else 'normal'))

for name in ('positive','portrait'):
    red,green,blue=render(np.uint8([[[90,139,43]]]),name,False)[0,0]
    assert green>red>blue, name
ramp=np.repeat(np.arange(256,dtype=np.uint8)[None,:,None],3,axis=2)
bw=render(ramp,'hicontrast',False)[0,:,0]
assert np.diff(bw).min()>=0 and len(np.unique(bw[:45]))>=8 and len(np.unique(bw[-45:]))>=8

# Reuse one mutable DNN per thread. A changed model must be loaded afresh.
from tempfile import TemporaryDirectory
from pathlib import Path
from threading import Thread
from unittest.mock import Mock
import matching
with TemporaryDirectory() as folder:
    model = Path(folder)/'model.onnx'
    model.write_bytes(b'a')
    loader = Mock(side_effect=lambda _: object())
    first = matching._person_net(model, loader)
    assert matching._person_net(model, loader) is first
    seen = []
    worker = Thread(target=lambda: seen.append(matching._person_net(model, loader)))
    worker.start()
    worker.join()
    assert seen[0] is not first
    model.write_bytes(b'changed')
    assert matching._person_net(model, loader) is not first
    assert loader.call_count == 3
print('rendering PASS')
