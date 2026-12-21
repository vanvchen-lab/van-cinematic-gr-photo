"""Synthetic cases with known boundaries, independent of detector availability."""
from unittest.mock import patch
import numpy as np
from PIL import Image
import vision
import matching

if not __debug__:
    raise SystemExit("optimized Python disables assertions")


def crop(a, boxes=()):
    report = {}
    box = vision.choose(Image.fromarray(a), 2, boxes, report=report)
    return box, report


a = np.full((400,400,3), 100, np.uint8)
a[:120,:200] = 80
a[:120,200:] = 120
a[280:,:200] = 120
a[280:,200:] = 80
box, report = crop(a)
assert len(report['bands']) == 3 and box[1]<120<280<box[3], report
gradient = np.broadcast_to(np.linspace(0,255,400,dtype=np.uint8)[:,None,None], a.shape)
assert len(crop(gradient)[1]['bands']) == 1

a[:] = 110
a[155:235,160:240] = (220,40,30)
_, forced = crop(a, [(0,0,10,10)])
assert 'cut' in forced['reasons'] and forced['review'], forced
box, safe = crop(a)
assert box[1]<155 and box[3]>235 and 'cut' not in safe['reasons']
assert crop(a, [(0,0,10,10)])[1] == forced
# A single saturated row cannot establish a warm horizon.
wall = Image.new('RGB',(120,90),(145,140,130))
wall.paste((255,120,0),(0,20,120,21))
with patch('vision.infer',return_value=[]), patch('matching.person_area',return_value=0):
    assert next(iter(matching.rank(wall))) not in ('golden','fuji_eterna','bluehour')

# A cool sky supports a weaker, sustained amber band, never a single row.
sky = Image.new("RGB", (120, 90), (133, 130, 125))
sky.paste((100, 130, 150), (0, 0, 120, 12))
with patch("vision.infer", return_value=[]), patch("matching.person_area", return_value=0):
    sky.paste((160, 140, 120), (0, 35, 120, 36))
    assert next(iter(matching.rank(sky))) != "golden"
    sky.paste((160, 140, 120), (0, 35, 120, 38))
    assert next(iter(matching.rank(sky))) == "golden"

# A 64x64 detection in the padded part of a panorama contributes no area.
for row, expected in [(4, 1), (10, .5), (16, 0)]:
    area = matching._visible_area(np.array([[0.,0.,np.log(4),np.log(4)]]),
                                  np.array([40*row+8]), 16, (640,160))
    assert np.isclose(area, expected*64**2/(640*160))

# Accumulation in float32 can invent contrast on a constant bright frame.
blank = Image.new('RGB', (512,512), (233,233,233))
diag = {}
assert vision.choose(blank, 2, [], report=diag) == (0,128,512,384)
assert diag['retained'] == 1 and diag['reasons'] == []
vision.choose(blank, 2, [(0,0,10,10)], (0,480,20,512), report=diag)
assert diag['reasons'] == ['focal']
vision.choose(blank, 1, [], report=diag)
assert diag['cut_risk'] == [0,0] and diag['reasons'] == []

# Thin alternating strokes have the same strip average as the background.
a[:] = 110
a[195:205, ::2] = 180
a[195:205, 1::2] = 40
assert crop(a)[1]['retained'] == 1
_, forced = crop(a, [(0,0,1,1)])
assert forced['cut_risk'][0] == 0 and 'cut' in forced['reasons']
assert len(forced['bands']) == 1
# Uniform detail along the movable axis should not pull a crop to an edge.
a[:] = 110
a[:, ::2] = 142
a[:, 1::2] = 78
assert crop(a)[0] == (0,100,400,300)
assert vision.choose(Image.fromarray(a.transpose(1,0,2)), .5, []) == (100,0,300,400)
# Resampling RGB along different axes first can change the optimum by pixels.
noise = np.random.default_rng(10).integers(0, 256, (600, 410, 3), dtype=np.uint8)
vertical, diag = crop(noise)
horizontal_diag = {}
horizontal = vision.choose(Image.fromarray(noise.transpose(1, 0, 2)), .5, [],
                           report=horizontal_diag)
assert horizontal == (vertical[1], vertical[0], vertical[3], vertical[2])
assert horizontal_diag == dict(diag, axis="x")

# Dense blue fabric is not an open sky. A bright, warm sky can be framed
# by buildings even if no full-width row is uniform.
with patch("vision.infer", return_value=[]), patch("matching.person_area", return_value=0):
    weave = np.full((90,120,3), [85,109,126], np.uint8)
    weave[:,::2] += 40
    assert matching.PROFILES[next(iter(matching.rank(Image.fromarray(weave))))][0] == "street"
    canyon = Image.new("RGB",(120,90),(80,70,50))
    canyon.paste((255,190,140),(32,0,88,45))
    assert next(iter(matching.rank(canyon))) == "golden"
print("rules PASS")
