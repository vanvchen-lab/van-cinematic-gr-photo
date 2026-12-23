"""No repeated correction, mask drift, or stale task reuse after a restart."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from PIL import Image
from test_audit import run
from workflow import decision

with TemporaryDirectory() as tmp,patch("vision.infer",return_value=[]),patch("matching.person_area",return_value=0):
    d=Path(tmp)
    src=d/"first.png"
    lock=d/"person.png"
    out=d/"finish.png"
    Image.new("RGB",(180,180),(134,84,61)).save(src)
    m=Image.new("L",(180,180))
    m.paste(255,(64,1,121,177))
    m.save(lock)
    log=run(src,out,"--choice-log","--subject-original","--recipe","selective","--subject-mask",lock,"--bar-scale",0,"--no-deliver-rotate")
    assert "pending_generation=1" in log
    path=d/"finish_outpaint_meta.json"
    x=0
    for i in range(5):
        info=json.loads(path.read_text(encoding="utf-8"))
        assert info["task"]["choice_log"]
        x+=info["paste_x"]
        generated=d/"generated.png"
        Image.new("RGB",info["canvas"],(134,84,61)).save(generated)
        merged=d/f"merged{i}.png"
        run(src,merged,"--mode","merge","--generated",generated,"--meta",path)
        if not info["remaining"]:
            break
        src=merged
        run(src,d/f"stage{i}.png","--mode","outpaint-canvas","--previous-meta",path)
        path=d/f"stage{i}_meta.json"
    assert i>0 and not out.exists()
    argv=[sys.executable,"-B",str(Path(__file__).with_name("resume_grade.py")),str(merged),
          "--meta",str(path),"--subject-mask",str(lock),"-o",str(out)]
    finished=subprocess.run(argv,check=True,capture_output=True,text=True)
    assert "input_sha256" in finished.stderr and '"input_sha256": null' not in finished.stderr
    with Image.open(out) as final:
        pixels=np.asarray(final)
        assert np.ptp(pixels[:,:x+64],axis=2).max()==0
        assert np.all(pixels[1:177,x+64:x+121]==[134,84,61])
    m.putpixel((55,55),255)
    m.save(lock)
    bad=subprocess.run(argv[:-1]+[str(d/"bad.png")],capture_output=True,text=True)
    assert bad.returncode and "changed asset" in bad.stderr and not (d/"bad.png").exists()
    log=run(src,d/"manual.png","--fit","pad","--recipe","auto","--no-deliver-rotate")
    assert decision(log)["recipe"] in log
print("recovery PASS")

from types import SimpleNamespace
from seams import seam_guard
job=SimpleNamespace()
guard=seam_guard(job)
with patch("seams.seams",side_effect=["minor","ok","rework"]):
    guard(None,0,1,False)
    guard(None,0,1,False)
    assert job.review and job.seam_severity=="minor"
    try:
        guard(None,0,1,False)
    except ValueError:
        pass
    else:
        raise AssertionError("accepted severe join")
