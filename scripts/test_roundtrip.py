"""Tile reconstruction, original protection, feedback provenance and multi-region scoring."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from PIL import Image
from decision import native_regions
from test_audit import run
from expansion import read
from expansion_tiles import split, join, layout, rotate
from record_choice import record
from preferences import feedback, apply
from evaluate_choices import evaluate


def refuse(call):
    try:
        call()
    except (ValueError, OSError):
        return
    raise AssertionError("invalid data accepted")


def replay(d,src,photo,vertical):
    kit=d/"canvas.png"
    opts=('--format','portrait20','--target-height',720) if vertical else ('--target-width',720)
    run(src,kit,'--mode','outpaint-canvas',*opts)
    meta=read(d/"canvas_meta.json")
    tiles=d/"tiles"
    with Image.open(kit) as canvas:
        assert split(canvas,meta,tiles,256,48)>=4
        _,v,plan=layout(canvas,meta,256,48)
        assert v==vertical
        out=d/"generated.png"
        refuse(lambda:join(canvas,meta,tiles,out))
        for name,box,width,i in plan:
            piece=rotate(rotate(photo,v).crop(box),v)
            with Image.open(tiles/(name+"_mask.png")) as mask:
                assert piece.size==mask.size
                piece.paste((255,0,255),(0,0,*piece.size),mask.point(lambda x:255-x))
            piece.save(tiles/(name+"_generated.png"))
        bad=tiles/(name+"_generated.png")
        blob=bad.read_bytes()
        piece.save(bad,icc_profile=b"broken")
        refuse(lambda:join(canvas,meta,tiles,out))
        assert not out.exists()
        Image.new("RGB",piece.size,"red").save(bad)
        refuse(lambda:join(canvas,meta,tiles,out))
        assert not out.exists()
        bad.write_bytes(blob)
        join(canvas,meta,tiles,out)
        with Image.open(out) as restored:
            assert restored.info.get('icc_profile')
            assert restored.tobytes()==photo.tobytes()
        merged=d/"merged.png"
        log=run(src,merged,"--mode","merge","--meta",d/"canvas_meta.json","--generated",out)
        assert "changed_pixels=0" in log and Image.open(merged).tobytes()==photo.tobytes()


for vertical in (False,True):
    with TemporaryDirectory() as tmp:
        d=Path(tmp)
        src=d/"src.png"
        photo=Image.linear_gradient("L").resize((720,540)).point(lambda x:80+x//3).convert("RGB")
        if not vertical:
            photo.crop((90,0,630,540)).save(src)
            replay(d,src,photo,False)
        if vertical:
            photo=rotate(photo,True)
            photo.crop((0,90,540,630)).save(src)
            replay(d,src,photo,True)
print('tile roundtrip PASS')
with TemporaryDirectory() as tmp,patch("vision.infer",return_value=[]),patch("matching.person_area",return_value=0):
    d=Path(tmp)
    src=d/"sample.png"
    log=d/"sample.log"
    prefs=d/"prefs.json"
    pred=d/"pred.json"
    Image.new("RGB",(240,120),(87,139,49)).save(src)
    log.write_text(run(src,d/"out.png","--format","univisium","--choice-log"),encoding="utf-8")
    row=record(src,log,prefs,"positive","negative")
    prior=feedback(prefs)
    scores=apply(dict(positive=75,negative=75),row['scene'],prior)
    assert scores["positive"]>75>scores["negative"]
    refuse(lambda:record(src,log,prefs,"positive"))
    biased=d/"biased.log"
    biased.write_text(run(src,d/"again.png","--format","univisium","--choice-log","--preferences",prefs),encoding="utf-8")
    refuse(lambda:record(src,biased,d/"leak.json"))
    prediction=record(src,log,pred)
    refuse(lambda:feedback(pred))
    assert evaluate(prior,[prediction])['n']==1
    Image.new("RGB",(240,120),"red").save(src)
    refuse(lambda:record(src,log,d/"other.json","positive"))
    assert not (d/"other.json").exists()
im=Image.new("RGB",(1024,800),"gray")
faces=[(10,10,80,100),(800,450,880,550)]
samples=native_regions(im,faces)
assert 2<=len(samples)<=7 and sum(bool(boxes) for _,boxes in samples)>=2
print("feedback + native review PASS")

# Only show reviewed alternatives. An explicitly locked subject has no rival.
from preview import finalists
assert finalists({'portrait':90,'flash':89,'standard':67,'positive':45})==['portrait','flash','standard']
assert finalists({'selective':100,'portrait':90},locked=True)==['selective']
print("reviewed preview ranks PASS")
