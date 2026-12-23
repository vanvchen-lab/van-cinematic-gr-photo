"""Read-only inventory and optional independent rebake against both live generations."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile
import zipfile
from unittest.mock import patch
import bake_luts


def verify(folder,expected=None):
    manifest=(folder/'manifest.json').read_bytes()
    data=json.loads(manifest)
    generation=data['generation']
    if not re.fullmatch(r'\.generation-[a-zA-Z0-9_-]+',generation):
        raise ValueError('invalid LUT generation')
    active=folder/generation
    if active.is_symlink() or (active/'manifest.json').read_bytes()!=manifest:
        raise ValueError('manifest snapshot mismatch')
    files={f'van-{k}.cube' for k in bake_luts.RECIPES}
    if not (len(files)==len(bake_luts.RECIPES) and set(data['profiles'])==set(data['files'])==files
            and files=={p.name for p in folder.glob('*.cube')}
            and data['size']==33 and 'selective' in data['spatial_only']):
        raise ValueError('invalid LUT inventory')
    for name,digest in data['files'].items():
        blob=(folder/name).read_bytes()
        if hashlib.sha256(blob).hexdigest()!=digest or blob!=(active/name).read_bytes():
            raise ValueError('content mismatch '+name)
    if expected:
        new=json.loads((expected/'manifest.json').read_text(encoding="utf-8"))
        for key in ('files','profiles','size','domain','spatial_only'):
            if new[key]!=data[key]:
                raise ValueError('rebake mismatch '+key)
    inactive=sorted(p.name for p in folder.glob('.generation-*') if p!=active and p.is_dir())
    print(json.dumps(dict(folder=str(folder),active=generation,verified=len(files),
                          rebaked=bool(expected),inactive=inactive)))
    return [folder/name for name in inactive]


def archive(live, folders, dest):
    if dest.resolve().is_relative_to(live.resolve()):
        raise ValueError("choose an archive outside luts")
    expected={}
    with zipfile.ZipFile(dest,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=1) as output:
        for folder in folders:
            if folder.is_symlink():
                raise ValueError("unexpected generation link")
            for path in sorted(folder.iterdir()):
                if path.is_symlink() or not path.is_file():
                    raise ValueError("unexpected LUT entry")
                key=path.relative_to(live).as_posix()
                content=path.read_bytes()
                expected[key]=hashlib.sha256(content).digest()
                output.writestr(key,content)
    with zipfile.ZipFile(dest) as saved:
        if set(saved.namelist())!=set(expected) or any(
            hashlib.sha256(saved.read(k)).digest()!=v for k,v in expected.items()):
            raise ValueError("archive verification failed")
    print("archived and verified",len(expected),"files, originals retained")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rebake',action='store_true',help='use temporary storage only')
    parser.add_argument("--archive-to",type=Path,help="new ZIP of inactive generations, keeps all originals")
    args=parser.parse_args()
    folders=[]
    live=bake_luts.OUT
    with tempfile.TemporaryDirectory() as tmp:
        for rich in (False,True):
            sub='rich' if rich else ''
            if args.rebake:
                with patch.object(bake_luts,'OUT',Path(tmp)):
                    bake_luts.bake(rich=rich)
            folders.extend(verify(live/sub,Path(tmp)/sub if args.rebake else None))
    if args.archive_to:
        archive(live,folders,args.archive_to)


if __name__=='__main__':
    main()
