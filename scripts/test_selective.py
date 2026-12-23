"""Subject colour is spatial, and mask coordinates must match framing."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import numpy as np
from PIL import Image
import cinematic_frame as c
from test_audit import run

def main():
    im = Image.new("RGB",(440,165),(34,132,226))
    im.paste((216,64,46),(100,0,275,165))
    mask = Image.new("L",im.size,0)
    mask.paste(255,(100,0,275,165))
    mask.paste(128,(99,0,100,165))
    ref = Image.composite(im,im.convert("L").convert("RGB"),mask)
    np.testing.assert_array_equal(c.grade(im,"selective",subject_mask=mask,subject_original=True),ref)
    blended = np.asarray(c.grade(im,"selective",subject_mask=mask))
    assert np.ptp(blended[:,0],axis=1).max()==0
    assert 85 < np.ptp(blended[0,150]) < 145
    assert 0 < np.ptp(blended[0,99]) < np.ptp(blended[0,150])
    with TemporaryDirectory() as tmp, patch("vision.infer",return_value=[]), patch("matching.person_area",return_value=0):
        src,m,a,b,s = [Path(tmp)/(k+".png") for k in ("input","subject","auto","manual","sheet")]
        im.save(src)
        mask.save(m)
        opts = ["--subject-original","--subject-mask",m,"--bar-scale",0,"--no-deliver-rotate"]
        assert "recipe=selective" in run(src,a,*opts,"--recipe","auto")
        run(src,b,*opts,"--recipe","selective")
        np.testing.assert_array_equal(Image.open(a),ref)
        np.testing.assert_array_equal(Image.open(b),ref)
        log=run(src,s,"--mode","preview","--subject-original","--subject-mask",m,"--grid","none")
        assert "recommended=selective " in log and "recipes=38" in log
        np.testing.assert_array_equal(Image.open(s).crop((440,3464,880,3629)),ref)
        with patch("subject_colour.person_mask",return_value=mask):
            log=run(src,s,"--mode","preview","--recipe","selective","--grid","none","--overwrite")
            assert "recipes=38" in log and "recommended=selective " in log
            np.testing.assert_array_equal(Image.open(s).crop((440,3464,880,3629)),blended)
        assert "overwrite input" in run(src,m,*opts,"--overwrite","--recipe","auto",fail=True)
        for bad in (Image.new("L",(40,30)),Image.new("RGB",im.size),Image.new("L",im.size,255)):
            bad.save(m)
            assert "mask" in run(src,b,*opts,"--recipe","selective","--overwrite",fail=True)
        with patch("subject_colour.person_mask",side_effect=OSError):
            assert "mask" in run(src,b,"--recipe","selective","--overwrite",fail=True)
    assert len(c.PHOTO_RECIPES)==38 and set(c.COLOUR_FINISH)==set(c.BRANDS)
    try:
        c.grade(im,"selective",spatial=False,subject_mask=mask)
    except ValueError as exc:
        assert "LUT" in str(exc)
    else:
        raise AssertionError("spatial colour cannot be sampled as a global LUT")
    subject = Image.new("RGB",im.size,(127,129,130))
    subject.paste((220,55,52),(100,0,275,165))
    with patch("vision.infer",return_value=[(105,20,238,140)]), patch("matching.person_area",return_value=.4):
        with patch("subject_colour.person_mask",return_value=mask):
            result={}
            assert next(iter(c.rank(subject,selection=result)))=="selective"
            assert result["mask"] is mask
            assert "selective" not in c.rank(im,selection={})
        with patch("subject_colour.person_mask",side_effect=OSError):
            assert "selective" not in c.rank(subject,selection={})
    print("selective PASS")
if __name__=="__main__":
    main()
