"""Read-only inventory and optional independent rebake against both live generations."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile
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
    if not (len(files)==36 and set(data['profiles'])==set(data['files'])==files
            and files=={p.name for p in folder.glob('*.cube')}
            and data['size']==33 and 'selective' in data['spatial_only']):
        raise ValueError('invalid LUT inventory')
    for name,digest in data['files'].items():
        blob=(folder/name).read_bytes()
        if hashlib.sha256(blob).hexdigest()!=digest or blob!=(active/name).read_bytes():
            raise ValueError('content mismatch '+name)
    if expected:
        new=json.loads((expected/'manifest.json').read_text())
        for key in ('files','profiles','size','domain','spatial_only'):
            if new[key]!=data[key]:
                raise ValueError('rebake mismatch '+key)
    inactive=sorted(p.name for p in folder.glob('.generation-*') if p!=active and p.is_dir())
    print(json.dumps(dict(folder=str(folder),active=generation,verified=len(files),
                          rebaked=bool(expected),inactive=inactive)))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rebake',action='store_true',help='use temporary storage only')
    args=parser.parse_args()
    live=bake_luts.OUT
    with tempfile.TemporaryDirectory() as tmp:
        for rich in (False,True):
            sub='rich' if rich else ''
            if args.rebake:
                with patch.object(bake_luts,'OUT',Path(tmp)):
                    bake_luts.bake(rich=rich)
            verify(live/sub,Path(tmp)/sub if args.rebake else None)


if __name__=='__main__':
    main()
