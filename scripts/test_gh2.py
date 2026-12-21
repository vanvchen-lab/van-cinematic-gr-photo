if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import json
from pathlib import Path
import numpy as np
from PIL import Image
import cinematic_frame as c
import vision

im = Image.new("RGB", (532, 400))
for ratio in (2, 2.66):
    for photo in (im, Image.new("RGB", (1300, 400))):
        w,h = photo.size
        base = vision.choose(photo, ratio, [])
        focus = (w-250,h-150,w,h)
        shifted = vision.choose(photo, ratio, [], focus)
        assert sum(shifted[:2]) > sum(base[:2])
        assert vision.choose(photo, ratio, [base], focus) == base
        for invalid in ((0,0,w,h+1), (1,2,1,3)):
            try:
                vision.choose(photo, ratio, [], invalid)
            except ValueError:
                continue
            raise AssertionError(invalid)
        try:
            vision.choose(photo, ratio, [(0,0,w,h)], focus)
        except ValueError:
            continue
        raise AssertionError('hard box ignored')

def sample(step):
    return np.vstack([c.grain_field(512,y,min(y+step,512),7,.36)
                      for y in range(0,512,step)])
a = sample(192)
np.testing.assert_array_equal(a, sample(37))
assert abs(a.std()-1)<.015 and .05 < (a[:,1:]*a[:,:-1]).mean() < .2
lamp = np.zeros((400,800,3),np.uint8)
lamp[130:270,330:470] = 255
for hdf in (0, .6):
    def render(tail):
        c.RECIPES['neon']['tail'] = tail
        return np.asarray(c.grade(Image.fromarray(lamp),'neon',grain_scale=0,hdf=hdf)).astype(int)
    original = c.RECIPES['neon']['tail']
    diff = render(original)-render(0)
    c.RECIPES['neon']['tail'] = original
    assert diff.max() <= 2 and diff.min() >= 0 and diff.sum()>0
profiles = json.loads((Path(__file__).resolve().parents[1]/'luts/manifest.json').read_text(encoding="utf-8"))['profiles']
for name in c.RECIPES:
    p = profiles[f'van-{name}.cube']
    assert p['recipe']==name and p['strength']==1 and 'grain' in p['excluded']
import os
if os.getenv("VAN_SSIMULACRA2"):
    import accept_seams
    accept_seams.fixture(os.environ["VAN_SSIMULACRA2"])
else:
    print("SKIP SSIMULACRA2 fixture (set VAN_SSIMULACRA2)")
print("gh2 PASS")
