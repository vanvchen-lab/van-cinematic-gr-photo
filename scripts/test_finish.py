"""Check optical isolation, branch coverage and brand rendering."""
from PIL import Image
import numpy as np
import cinematic_frame as c

if not __debug__:
    raise SystemExit("optimized Python disables assertions")
a = np.random.default_rng(1).integers(0,256,(180,320,3),dtype=np.uint8)
im = Image.fromarray(a)
mask = Image.new("L",im.size)
mask.paste(255,(90,0,230,180))
for key in c.BRANDS:
    initial = np.asarray(c.grade(im,key,finish=True))
    assert np.abs(initial.astype(float)-np.asarray(c.grade(im,key))).mean() > .1
    blurred = np.asarray(c.grade(im,key,finish=True,focus_mask=mask))
    assert np.array_equal(initial[:,90:230],blurred[:,90:230])
    assert blurred[:,:80].std()<initial[:,:80].std()
red = Image.new("RGB",im.size,"blue")
red.paste("red",(90,0,230,180))
assert np.array_equal(c.defocus(red,mask,4),red)

flat = np.full((64,16,3),90.)
patch = flat.copy()
patch[24:40,:,2] += 14
assert c.flat_step(flat,patch)
assert not c.flat_step(flat,flat+5)

from test_audit import run
from tempfile import TemporaryDirectory
from pathlib import Path
with TemporaryDirectory() as tmp:
    src, matte, dest = [Path(tmp)/(n+'.png') for n in ('source','mask','output')]
    im.save(src)
    mask.save(matte)
    opts = ['--smart-crop','--subject-rect',90,5,200,175]
    assert 'pending_generation=1' in run(src,dest,*opts)
    import json
    kit = json.loads((dest.parent/'output_outpaint_meta.json').read_text(encoding="utf-8"))
    bounds = (kit["paste_x"],kit["paste_y"],kit["paste_x"]+im.width,kit["paste_y"]+im.height)
    np.testing.assert_array_equal(Image.open(dest.parent/'output_outpaint.png').crop(bounds),im)
    assert Image.open(dest.parent/'output_outpaint_mask.png').crop(bounds).getextrema()==(0,0)
    assert not dest.exists()
    assert 'overwrite input' in run(src,matte,'--overwrite','--focus-mask',matte,fail=True)
    run(src,dest,'--recipe','canon_portrait','--focus-mask',matte,'--finish','--fit','pad')
    assert dest.is_file()
    assert 'pending_generation=1' in run(src,dest,'--overwrite','--smart-crop',
        '--subject-rect',10,2,40,18,'--subject-rect',90,155,200,175)
    assert 'invalid --subject-rect' in run(src,dest,'--overwrite','--smart-crop',
        '--subject-rect',10,2,400,18,fail=True)
    assert 'F+' not in run(src,dest,'--classic','--overwrite','--recipe','standard','--finish')
    mask.paste(0,(0,0,320,180))
    mask.paste(255,(90,60,230,120))
    mask.save(matte)
    auto = run(src,dest,'--overwrite','--recipe','auto','--rich','--finish','--focus-mask',matte)
    recipe = auto.split('recipe=')[-1].split()[0]
    sheet = run(src,dest,'--overwrite','--mode','preview','--rich','--finish','--focus-mask',matte)
    assert 'recommended='+recipe+' ' in sheet
ramp = Image.fromarray(np.tile(np.arange(256,dtype=np.uint8),(16,1))).convert("RGB")
for key in c.BRANDS:
    y = np.asarray(c.grade(ramp,key,grain_scale=0,vignette=0,finish=True).convert("L"),int)
    assert y[:,6:20].min()>=5
    assert np.min(np.diff(y,axis=1))>=-1,key
night = Image.new('RGB',(320,180),(4,5,7))
def dark_fraction(finish):
    return (np.asarray(c.grade(night,"gr_night",finish=finish).convert("L"))<5).mean()
assert dark_fraction(True)<.01 and dark_fraction(False)>.03

# A wide source needs extra height even when the requested format is landscape.
from unittest.mock import patch
with TemporaryDirectory() as tmp, patch("vision.detect",return_value={k: __import__("vision").Detection("ok", []) for k in ("face","hand")}), patch("matching.person_area",return_value=0):
    folder=Path(tmp)
    src,dest,gen,merged=[folder/n for n in ("wide.png","result.jpg","generated.png","merged.png")]
    Image.new("RGB",(600,200),(70,100,125)).save(src)
    opts=["--smart-crop","--subject-rect",2,0,598,180,"--format","univisium"]
    assert "pending_generation=1" in run(src,dest,*opts)
    meta=folder/"result_outpaint_meta.json"
    payload=json.loads(meta.read_text(encoding="utf-8"))
    assert payload["canvas"]==[600,300] and payload["top_px"]==0 and payload["bottom_px"]==100
    assert not dest.exists()
    assert "unsafe or existing" in run(src,dest,*opts,fail=True)
    Image.new("RGB",(600,300),(70,100,125)).save(gen)
    assert "changed_pixels=0" in run(src,merged,"--mode","merge","--generated",gen,"--meta",meta)
    assert "graded_seam_axis=y" in run(merged,dest,"--format","univisium","--seam-meta",meta)
print("finish PASS")
