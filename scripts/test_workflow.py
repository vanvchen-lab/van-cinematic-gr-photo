"""Exercise real command defaults, protection, recovery and resource limits."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from PIL import Image
from test_audit import run
from test_contract import options

for flags in [("--presentation","phone"),("--rich",),("--finish",),("--recipe","auto"),
              ("--recipe","canon_land"),("--smart-crop",),("--strength","0.85")]:
    args=options(*flags)
    assert args.studio and args.smart_crop and args.require_protection, flags
    assert args.recipe==("canon_land" if "canon_land" in flags else "auto")
with TemporaryDirectory() as tmp, patch("vision.infer",return_value=[]),patch("matching.person_area",return_value=0):
    d=Path(tmp)
    src,mask,out=[d/x for x in ("in.png","lock.png","out.png")]
    Image.new("RGB",(400,400),"gray").save(src)
    m=Image.new("L",(400,400))
    m.paste(255,(178,10,218,390))
    m.save(mask)
    log=run(src,out,"--focus-mask",mask,"--rich","--recipe","canon_portrait")
    assert "pending_generation=1" in log and not out.exists()
    meta=json.loads((d/"out_outpaint_meta.json").read_text(encoding="utf-8"))
    assert meta["task"]["recipe"]=="canon_portrait" and meta["task"]["rich"]
    assert meta["task"]["focus_mask"]=="lock.png"
    assert "pending_generation=1" not in run(src,out,"--focus-mask",mask,fail=True)
    m.paste(0,(0,0,400,400))
    m.paste(255,(50,12,80,42))
    m.save(mask)
    assert "protected=1" in run(src,out,"--focus-mask",mask,"--recipe","standard")
from workflow import preflight
try:
    preflight((4000,6000),2.66,options())
except ValueError as e:
    assert "15960" in str(e)
else:
    raise AssertionError("accepted oversized final canvas")
from safeguards import narrow_bands, BAND_ROWS
from vision import protected
try:
    protected({},True)
except ValueError:
    pass
else:
    raise AssertionError("strict mode accepted incomplete detections")
with narrow_bands(True):
    assert preflight((3000,4000),2.66,options("--narrow-bands"))["final"]==[10640,4000]
assert BAND_ROWS.get()==192

from evaluate_choices import evaluate
from preferences import apply
row=dict(sha256="b"*64,scene="portrait",recipe="portrait")
pred=dict(row,recipe="flash",top3=["flash","portrait","standard"])
result=evaluate([row],[pred])
assert result["top1"]==0 and result["top3"]==1
for invalid in (([row],[pred],[row]),([row,row],[pred],[]),([row],[],[])):
    try:
        evaluate(*invalid)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid preference evaluation")
assert apply({"portrait":50},"portrait",[dict(row,sha256=f"{i:064x}") for i in range(40)])=={"portrait":55}
assert apply({"portrait":50},"portrait",[row]*40)=={"portrait":51.25}
print("workflow PASS")

with TemporaryDirectory() as tmp:
    d=Path(tmp)
    src=d/'src.png'
    Image.new("RGB",(320,160),(130,100,70)).save(src)
    lock=Image.new('L',(320,160))
    lock.paste(255,(60,20,123,110))
    lock.info['review']=True
    with patch("subject_colour.person_mask",return_value=lock),patch("pipeline.tone_review",return_value=False):
        log=run(src,d/'graded.png','--classic','--format','univisium','--recipe','selective')
        assert '"review": true' in log
    exif=Image.Exif()
    exif[274]=3
    path=d/'mask.png'
    lock.save(path,exif=exif)
    for flags in [('--recipe','selective','--subject-mask',path),('--focus-mask',path),('--depth-map',path)]:
        assert 'orientation' in run(src,d/'bad.png','--classic','--format','univisium',*flags,fail=True)
        assert not (d/'bad.png').exists()
    lock.save(path)
    assert "saved=" in run(src,d/"good.png","--classic","--format","univisium","--depth-map",path)
print('aligned masks and review propagation PASS')
