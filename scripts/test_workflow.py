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
assert apply({"portrait":50},"portrait",[row]*40)=={"portrait":55}
print("workflow PASS")
