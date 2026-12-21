"""Explicit controls must not silently downgrade a protected portrait."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image
from test_audit import run
import vision

with TemporaryDirectory() as tmp, patch('vision.infer',return_value=[]), patch('matching.person_area',side_effect=OSError):
    src,dst = [Path(tmp)/n for n in ('photo.png','output.png')]
    Image.new('RGB',(160,60),'white').save(src)
    assert 'body' in run(src,dst,'--smart-crop','--require-protection',fail=True)
    assert not dst.exists()
    for args in [('--recipe','positive','--subject-original'),('--grain',999),('--strength',100),('--vignette',40)]:
        run(src,dst,*args,fail=True)
        assert not dst.exists()
print('protection PASS')
