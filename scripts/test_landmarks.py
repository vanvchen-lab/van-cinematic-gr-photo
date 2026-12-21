"""Avoid severing a slender skyline feature when saliency is strongest below."""
if not __debug__:
    raise SystemExit('optimized Python disables assertions')
from PIL import Image, ImageDraw
import numpy as np
import vision

rng=np.random.default_rng(132)
sky=Image.new('RGB',(720,480),(153,187,224))
sky.paste(Image.fromarray(rng.integers(15,175,(220,720,3),dtype=np.uint8)),(0,260))
tower=sky.copy()
d=ImageDraw.Draw(tower)
d.polygon([(162,260),(171,72),(176,50),(181,72),(192,260)],fill=(57,74,94))
d.rectangle((165,78,188,100),fill=(220,226,235))
plain=vision.choose(tower,2,[])
assert plain[1]>50
from skyline import crown
lock=crown(tower)
assert lock and lock[1]<50 and lock[0]<176<lock[2]
assert vision.choose(tower,2,[lock])[1]<=lock[1]
assert crown(sky) is None
flat=sky.copy()
ImageDraw.Draw(flat).rectangle((0,10,720,27),fill='white')
assert crown(flat) is None
cloud=sky.copy()
ImageDraw.Draw(cloud).ellipse((68,40,400,98),fill='white')
assert crown(cloud) is None
print('landmark PASS')
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from test_audit import run
with TemporaryDirectory() as tmp,patch("vision.infer",return_value=[]),patch("matching.person_area",return_value=0):
    src,dst=[Path(tmp)/n for n in ('src.png','out.png')]
    tower.save(src)
    log=run(src,dst,"--studio","--format","univisium","--recipe","standard")
    assert 'skyline_lock=' in log and ('pending_generation=1' in log or 'smart_crop=' in log)
