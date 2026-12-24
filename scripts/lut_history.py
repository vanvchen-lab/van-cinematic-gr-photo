"""Verify, compare or export an immutable LUT snapshot without switching live recipes."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

ROOT=Path(__file__).resolve().parents[1]/"luts"


def snapshot(folder,key):
    if not re.fullmatch(r'\.generation-[a-zA-Z0-9_-]+',key):
        raise ValueError("invalid generation")
    src=folder/key
    file=src/'manifest.json'
    if src.is_symlink() or file.is_symlink():
        raise ValueError("unexpected link")
    meta=json.loads(file.read_text(encoding="utf-8"))
    entries=meta['files']
    if meta['generation']!=key or set(meta['profiles'])!=set(entries) or not entries:
        raise ValueError('inconsistent snapshot')
    for name,expected in entries.items():
        if not re.fullmatch(r'van-[a-zA-Z0-9_-]+\.cube',name):
            raise ValueError('unexpected filename')
        path=src/name
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError('corrupt snapshot '+name)
    return meta


def compare(folder,key,dest=None):
    meta=snapshot(folder,key)
    live=json.loads((folder/'manifest.json').read_text(encoding="utf-8"))
    old,current=meta['files'],live['files']
    if dest is not None:
        if dest.exists() or dest.is_symlink() or dest.resolve().is_relative_to(ROOT.parent.resolve()):
            raise ValueError("choose a new destination outside the skill")
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            stage=Path(tmp)/'snapshot'
            stage.mkdir()
            for name,digest in old.items():
                target=stage/name
                target.write_bytes((folder/key/name).read_bytes())
                if hashlib.sha256(target.read_bytes()).hexdigest()!=digest:
                    raise ValueError('export failed')
            (stage/'source-manifest.json').write_text(json.dumps(meta,indent=2),encoding="utf-8",newline="\n")
            stage.rename(dest)
    return dict(snapshot=key,active=key==live['generation'],count=len(old),
                changed=sorted(k for k in old.keys() & current.keys() if old[k]!=current[k]),
                absent_in_snapshot=sorted(current.keys()-old.keys()),only_in_snapshot=sorted(old.keys()-current.keys()))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rich",action="store_true")
    p.add_argument("--generation")
    p.add_argument("--export",type=Path)
    args=p.parse_args()
    if args.export and not args.generation:
        p.error("choose a specific generation to export")
    folder=ROOT/'rich' if args.rich else ROOT
    try:
        keys=[args.generation] if args.generation else sorted(f.name for f in folder.glob('.generation-*') if f.is_dir())
        for key in keys:
            print(json.dumps(compare(folder,key,args.export)))
    except (OSError,ValueError,TypeError,KeyError) as exc:
        p.error(str(exc))
