"""One production switch for smart framing, preview and automatic strength."""
if not __debug__:
    raise SystemExit('optimized Python disables assertions')
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from PIL import Image
from test_audit import run
import vision
with TemporaryDirectory() as tmp,patch('vision.infer',return_value=[]),patch('matching.person_area',return_value=0):
    src,a,b=[Path(tmp)/(f+'.png') for f in ('im','a','b')]
    Image.new("RGB",(360,180),(90,111,132)).save(src)
    log=run(src,a,'--studio')
    assert "smart_crop=" in run(src,b)
    assert a.read_bytes()==b.read_bytes()
    assert "recipe=positive" in run(src,b,"--classic","--overwrite")
    b.unlink()
    assert 'smart_crop=' in log and 'auto_strength=' in log
    run(src,b,'--recipe','auto','--smart-crop','--require-protection','--auto-strength')
    assert a.read_bytes()==b.read_bytes()
    assert 'recipe=gr_snap' in run(src,a,'--studio','--recipe','gr_snap','--overwrite')
    log=run(src,b,'--studio','--strength',.85,'--overwrite')
    assert 'auto_strength=' not in log and 'smart_crop=' in log
    with patch("matching.person_area",side_effect=RuntimeError):
        run(src,b,'--studio','--overwrite',fail=True)
    with patch("vision.infer",return_value=[(120,10,230,170)]):
        assert 'pending_generation=1' in run(src,b,'--studio','--overwrite')
        fresh = Path(tmp) / "protected.png"
        assert "pending_generation=1" in run(src, fresh)
        assert not fresh.exists()
        for suffix in (".png", "_mask.png", "_prompt.txt", "_meta.json"):
            assert (fresh.parent / ("protected_outpaint" + suffix)).is_file()
print("studio PASS")
