"""When no detector names a subject, do not cut through a dominant shape or lose a layer."""
if not __debug__:
    raise SystemExit('optimized Python disables assertions')
from PIL import Image,ImageDraw
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from test_audit import run
import vision

blank=Image.new("RGB",(540,360),"gray")
icon=blank.copy()
ImageDraw.Draw(icon).ellipse((62,55,478,305),fill=(210,40,22))
def check(im):
    diag={}
    rect=vision.choose(im,6/13,[],report=diag)
    return vision.structure_risk(im,rect,diag)
assert check(icon)
assert not check(blank)
small=blank.copy()
ImageDraw.Draw(small).ellipse((226,144,314,232),fill=(210,40,22))
assert not check(small)
with TemporaryDirectory() as tmp,patch("vision.infer",return_value=[]),patch("matching.person_area",return_value=0):
    src,out=Path(tmp)/'photo.png',Path(tmp)/'output.png'
    icon.save(src)
    log=run(src,out,'--studio','--format','portrait195')
    assert 'structure_lock=' in log and 'pending_generation=1' in log and not out.exists()
    assert 'smart_crop=' in run(src,out,'--studio','--format','portrait195','--focal-rect',226,144,314,232)
    with patch("vision.infer",return_value=[(233,149,290,207)]):
        log=run(src,out,"--studio","--format","portrait195","--overwrite")
        assert 'pending_generation=1' in log and 'structure_lock=' in log
print('structure PASS')
