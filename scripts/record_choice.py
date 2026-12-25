"""Save an explicit choice or a blind prediction. Never learn from automatic outputs."""
import argparse
import hashlib
import json
from pathlib import Path
from preferences import choices
from recipes import PHOTO_RECIPES
from safeguards import staged, writer_lock
from workflow import decision


def record(image, log, output, confirmed=None, rejected=None):
    if output.suffix.lower()!='.json' or output.is_symlink() or any(
            output.resolve()==p.resolve() or output.exists() and output.samefile(p)
            for p in (image,log)):
        raise ValueError("use a separate JSON output")
    if log.stat().st_size>8_000_000:
        raise ValueError("one render log required")
    text=log.read_text(encoding="utf-8")
    if sum(line.startswith("decision_json=") for line in text.splitlines())!=1:
        raise ValueError("need exactly one image decision")
    events=[json.loads(line.split("=",1)[1]) for line in text.splitlines() if line.startswith("result_json=")]
    if len(events)!=1 or events[0].get('state') not in ('completed','preview'):
        raise ValueError("expected a completed preview or frame")
    with image.open("rb") as stream:
        key=hashlib.file_digest(stream,"sha256").hexdigest()
    if events[0].get("input_sha256")!=key:
        raise ValueError("image and log do not match, render with --choice-log")
    d=decision(text)
    row=dict(scene=d["scene"],recipe=confirmed or d["recipe"],sha256=key)
    if confirmed is None and (events[0].get('recipe') not in (None,d['recipe'])):
        raise ValueError("decision and completed recipe differ")
    if confirmed:
        if rejected:
            if rejected==confirmed:
                raise ValueError("choice conflicts with rejection")
            row['reject']=rejected
    else:
        if events[0].get("preference_overlap") or events[0].get("unverified_history"):
            raise ValueError("blind prediction needs disjoint preferences with image hashes")
        if rejected or len(d['top3'])!=3 or d["top3"][0]!=d["recipe"]:
            raise ValueError("need an automatic top three prediction")
        row.update(top3=d['top3'],prediction=True)
    with writer_lock(output.parent):
        rows=choices(output) if output.exists() else []
        if any(bool(r.get("prediction"))!=bool(row.get("prediction")) for r in rows):
            raise ValueError("store choices and predictions separately")
        if any(r.get("sha256")==key for r in rows):
            raise ValueError("already recorded this image")
        payload=json.dumps([*rows,row],ensure_ascii=False,indent=2)
        if len(payload.encode("utf-8"))>1_000_000:
            raise ValueError("start a new dataset")
        with staged([output],output.exists()) as temp:
            temp.write_text(payload,encoding="utf-8")
    return row


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("image",type=Path)
    p.add_argument("log",type=Path)
    p.add_argument("-o","--output",type=Path,required=True)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--confirmed",choices=PHOTO_RECIPES)
    mode.add_argument("--prediction",action="store_true")
    p.add_argument("--reject",choices=PHOTO_RECIPES)
    args=p.parse_args()
    try:
        print(json.dumps(record(args.image,args.log,args.output,args.confirmed,args.reject)))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError) as exc:
        p.error(str(exc))
