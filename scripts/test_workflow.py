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

# A failed or uncertain contour must remain a review item throughout a
# generated expansion, not just in the first command's transient stderr.
from types import SimpleNamespace
import subprocess
import sys

def last_result(log):
    return next(json.loads(s.partition('=')[2]) for s in reversed(log.splitlines())
                if s.startswith('result_json='))

def synthetic_body(im, *, boxes=None, props=None, objects=None):
    if boxes is not None:
        boxes.append((65,8,128,173))
    return .35

def synthetic_face_hand(im, kind):
    if kind=='face':
        yield (78,12,115,54)
    if kind=='hand':
        yield (66,114,85,151)

with TemporaryDirectory() as tmp,patch('vision.infer',side_effect=synthetic_face_hand),patch('matching.person_area',side_effect=synthetic_body):
    d=Path(tmp)
    src=d/'original.png'
    colour=(122,99,82)
    Image.new('RGB',(180,180),colour).save(src)
    subject=Image.new('L',(180,180));subject.paste(255,(65,8,128,173));subject.info['review']=True
    from subject_colour import _mask_bounds
    for i,mask_settings in enumerate((dict(side_effect=ValueError('uncertain contour')),dict(return_value=_mask_bounds(subject)))):
        final=d/f'final{i}.png'
        with patch('subject_colour.load_mask',**mask_settings) as load:
            log=run(src,final,'--format','univisium','--recipe','standard','--no-deliver-rotate')
            assert load.call_args.kwargs.get('bounds_only') is True
        event=last_result(log)
        assert event['state']=='pending_generation' and not final.exists(),log
        assert 'silhouette_review' in event['review_reasons'],event
        meta=Path(event['files'][3]); previous=src
        for step in range(5):
            info=json.loads(meta.read_text(encoding='utf-8'))
            assert 'silhouette_review' in info['review_reasons'],info['review_reasons']
            generated=d/f'generated{i}-{step}.png';Image.new('RGB',info['canvas'],colour).save(generated)
            merged=d/f'merged{i}-{step}.png'
            event=last_result(run(previous,merged,'--mode','merge','--generated',generated,'--meta',meta))
            assert 'silhouette_review' in event['review_reasons'],event
            with Image.open(merged) as image:
                assert 'silhouette_review' in json.loads(image.info['van_reviews'])['review_reasons']
            if event['state']=='ready_for_grade':
                break
            assert event['state']=='next_canvas'
            previous=merged
            canvas=d/f'canvas{i}-{step}.png'
            event=last_result(run(previous,canvas,'--mode','outpaint-canvas','--previous-meta',meta))
            assert event['state']=='pending_generation'
            meta=Path(event['files'][3])
        else:
            raise AssertionError('expansion did not finish')
        assert step>=1 and not final.exists()
        command=[sys.executable,'-B',str(Path(__file__).with_name('resume_grade.py')),str(merged),'--meta',str(meta),'-o',str(final)]
        resumed=subprocess.run(command,capture_output=True,text=True,check=True)
        event=last_result(resumed.stderr)
        assert event['state']=='completed' and 'silhouette_review' in event['review_reasons'],resumed.stderr
        assert final.exists()
print('silhouette review survives both multi-step expansion and final resume PASS')

# Default direction is evaluated once on the corrected image, never on
# the irrelevant outer screenshot shape. Explicit choices still win.
with TemporaryDirectory() as tmp,patch('vision.infer',return_value=[]),patch('matching.person_area',return_value=0):
    d=Path(tmp)
    for i,(size,rect,expected,other) in enumerate([
            ((220,320),(0,100,220,220),('xpan','univisium'),'portrait'),
            ((320,220),(100,0,220,220),('portrait195','portrait20'),'landscape')]):
        src=d/f'screen{i}.png'
        image=Image.new('RGB',size,'black');image.paste((122,99,82),rect);image.save(src)
        for j,correct in enumerate((('--strip-bars',),('--photo-rect',*rect))):
            log=run(src,d/f'auto{i}-{j}.png',*correct,'--recipe','standard','--no-deliver-rotate')
            event=last_result(log)
            assert event['format'] in expected and event['state']=='completed',log
            assert 'space=corrected' in log
        log=run(src,d/f'explicit{i}.png','--strip-bars','--auto-frame',other,'--recipe','standard','--no-deliver-rotate')
        assert last_result(log)['format'] not in expected,log
        fixed='portrait20' if i==0 else 'xpan'
        log=run(src,d/f'fixed{i}.png','--strip-bars','--format',fixed,'--recipe','standard','--no-deliver-rotate')
        assert last_result(log)['format']==fixed,log
print('old bars and confirmed photo rectangles preserve implicit content orientation PASS')

# A missing input (even when its intended output already exists) is a
# structured failed result. Never touch the existing file or the source.
with TemporaryDirectory() as tmp:
    d=Path(tmp);existing=d/'existing.png';missing=d/'missing.png'
    Image.new('RGB',(100,50),'gray').save(existing); original=existing.read_bytes()
    log=run(missing,existing,'--classic','--format','univisium','--overwrite',fail=True)
    assert last_result(log)['state']=='failed' and existing.read_bytes()==original
    log=run(existing,existing,'--classic','--format','univisium','--overwrite',fail=True)
    assert 'refusing to overwrite input' in log and existing.read_bytes()==original
    alias=d/'alias.png'
    if sys.platform=='linux':
        alias.hardlink_to(existing)
        log=run(existing,alias,'--classic','--format','univisium','--overwrite',fail=True)
        assert 'refusing to overwrite input' in log and alias.read_bytes()==original
print('structured path failure and input hardlink guard PASS')

# A reviewed, valid full-resolution mask must not disappear in the quick
# preview merely because its small pure foreground averages below 255.
# Render only that selective tile at proof size; all global tiles stay fast.
import preview
from PIL import ImageChops
with TemporaryDirectory() as tmp,patch('vision.infer',return_value=[]),patch('matching.person_area',return_value=0):
    d=Path(tmp);src=d/'small-colour.png';mask_file=d/'small-mask.png';sheet=d/'proof.png'
    image=Image.new('RGB',(880,440),(100,100,100));image.paste((210,30,40),(300,100,302,102));image.save(src)
    mask=Image.new('L',image.size);mask.paste(255,(300,100,302,102));mask.save(mask_file)
    assert mask.getextrema()==(0,255) and mask.resize((440,220),Image.LANCZOS).getextrema()[1]<255
    original=mask_file.read_bytes(); real=preview.grade; seen=[]
    def render_tile(im,recipe,*a,**kw):
        seen.append((recipe,im.size))
        # Only unrelated colour recipes are stubbed: the selective pixels
        # must go through the actual production renderer with the real mask.
        return real(im,recipe,*a,**kw) if recipe=='selective' else im
    with patch('preview.grade',side_effect=render_tile):
        log=run(src,sheet,'--format','univisium','--mode','preview','--recipe','selective',
                '--subject-mask',mask_file,'--subject-original','--no-rich','--grid','none')
    assert 'selective_tile_source=proof_size' in log and last_result(log)['state']=='preview',log
    assert seen.count(('selective',image.size))==1
    assert len([name for name,size in seen if name!='selective' and size==(440,220)])==37,seen
    with Image.open(sheet) as rendered:
        assert rendered.size==(880,19*246+246),rendered.size
        actual=rendered.crop((440,18*246+26,880,19*246))
        expected=Image.composite(image,image.convert('L').convert('RGB'),mask).resize((440,220),Image.LANCZOS)
        assert not ImageChops.difference(actual,expected).getbbox()
        assert max(actual.getpixel((150,50)))-min(actual.getpixel((150,50)))>0
    assert mask_file.read_bytes()==original
    # Full-size preview already has both endpoints; it must not use the
    # fallback and must retain all 38 recipe tiles plus the original slot.
    seen.clear(); full=d/'full.png'
    with patch('preview.grade',side_effect=render_tile):
        log=run(src,full,'--format','univisium','--mode','preview','--recipe','selective',
                '--subject-mask',mask_file,'--subject-original','--no-rich','--grid','none','--full-preview')
    assert 'selective_tile_source=' not in log and last_result(log)['state']=='preview',log
    assert len(seen)==38 and all(size==image.size for _,size in seen),seen
    with Image.open(full) as rendered:
        assert rendered.size==(880,20*246)
        assert not ImageChops.difference(rendered.crop((440,18*246+26,880,19*246)),expected).getbbox()
    # Normal quick path has valid pure endpoints at tile size and remains
    # exact to the previous resize-then-render contract; no native fallback.
    normal=mask.copy();normal.paste(255,(270,80,330,120));normal.save(mask_file)
    size=(440,220);scaled=normal.resize(size,Image.LANCZOS)
    assert scaled.getextrema()==(0,255)
    seen.clear(); quick=d/'normal.png'
    with patch('preview.grade',side_effect=render_tile):
        log=run(src,quick,'--format','univisium','--mode','preview','--recipe','selective',
                '--subject-mask',mask_file,'--subject-original','--no-rich','--grid','none')
    assert 'selective_tile_source=' not in log and last_result(log)['state']=='preview',log
    assert len(seen)==38 and all(dim==size for _,dim in seen),seen
    small=image.resize(size,Image.LANCZOS)
    normal_expected=Image.composite(small,small.convert('L').convert('RGB'),scaled)
    with Image.open(quick) as rendered:
        assert rendered.size==(880,20*246)
        assert not ImageChops.difference(rendered.crop((440,18*246+26,880,19*246)),normal_expected).getbbox()
    # Never synthesize white/black evidence for an invalid original mask.
    normal.point(lambda v:127 if v else 0).save(mask_file)
    invalid=d/'invalid.png'
    log=run(src,invalid,'--format','univisium','--mode','preview','--recipe','selective',
            '--subject-mask',mask_file,'--grid','none',fail=True)
    assert 'subject mask needs both black background and white foreground' in log
    assert last_result(log)['state']=='failed' and not invalid.exists()
print('tiny and normal selective preview, full inventory, exact pixels, invalid mask refusal PASS')
