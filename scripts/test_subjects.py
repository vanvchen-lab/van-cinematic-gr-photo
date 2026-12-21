"""Studio prioritises a prominent object, automatic neutral input stays monochrome."""
if not __debug__:
    raise SystemExit('optimized Python disables assertions')
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from PIL import Image
import numpy as np
import cinematic_frame as c
import matching
from test_audit import run

gray=Image.linear_gradient("L").convert("RGB")
with patch("vision.infer",return_value=[(90,55,155,127)]),patch("matching.person_area",return_value=.52):
    key=next(iter(c.recommend(gray,None,{})))
    assert key in c.MONO,key
    assert np.ptp(np.asarray(c.grade(gray,key,finish=True,rich=True)),axis=2).max()==0
objects=[(.8,(0,0,24,24)),(.9,(115,62,397,259)),(.7,(130,65,390,261))]
assert matching.prominent((512,320),objects)==(115,62,397,261)
assert matching.prominent((512,320),objects[:1]) is None
def detect(im,*,boxes=None,props=None,objects=None):
    if objects is not None:
        objects.append((115,62,397,261))
    return 0.
with TemporaryDirectory() as tmp,patch('vision.infer',return_value=[]),patch('matching.person_area',side_effect=detect):
    src,dst=Path(tmp)/'input.png',Path(tmp)/'output.png'
    gray.resize((512,320)).save(src)
    log=run(src,dst,'--studio','--format','portrait195')
    assert 'pending_generation=1' in log and 'object_lock=' in log and not dst.exists()
# Companions in a group are all part of the subject even if the biggest box is central.
assert matching.companions((600,400),[(.85,(100,84,285,301)),(.68,(310,139,491,302)),(.69,(1,1,6,6))])==[(100,84,285,301),(310,139,491,302)]
print('subjects PASS')
