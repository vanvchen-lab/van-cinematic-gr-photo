"""Read-only inventory and optional independent rebake against both live generations."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import re
import shutil
import tempfile
import zipfile
from unittest.mock import patch
import bake_luts


def _member(path, *, directory=False):
    if (path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction())
            or not (path.is_dir() if directory else path.is_file())):
        raise ValueError('missing or linked LUT member '+str(path))
    return path


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate key in LUT manifest')
    return result


def rebuild_missing(folder):
    """Rebuild a missing active snapshot from verified flat files.

    Git distribution cannot carry the .generation-* snapshot directories
    (gitignored), so a fresh clone has flat .cube files and manifest.json
    only. Rebuild the snapshot only after every flat file matches the
    manifest SHA-256; never overwrite an existing snapshot and never
    modify the flat files. Staging + rename keeps the rebuild atomic.
    """
    _member(folder,directory=True)
    manifest = _member(folder/'manifest.json').read_bytes()
    data = json.loads(manifest.decode('utf-8'), object_pairs_hook=_unique)
    generation = data.get('generation') if isinstance(data,dict) else None
    if not isinstance(generation,str) or not re.fullmatch(r'\.generation-[a-zA-Z0-9_-]+',generation):
        raise ValueError('invalid LUT generation')
    active = folder/generation
    if active.exists() or active.is_symlink():
        return False
    files = data.get('files')
    if not isinstance(files,dict) or len(files)!=37:
        raise ValueError('invalid LUT inventory for rebuild')
    for name,digest in files.items():
        if Path(name).name!=name or not name.endswith('.cube'):
            raise ValueError('invalid LUT file name '+str(name))
        blob = _member(folder/name).read_bytes()
        if hashlib.sha256(blob).hexdigest()!=digest:
            raise ValueError('refusing rebuild, content mismatch '+name)
    staging = folder/('.rebuild-'+generation)
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir()
    try:
        for name in files:
            shutil.copyfile(folder/name, staging/name)
        (staging/'manifest.json').write_bytes(manifest)
        os.rename(staging, active)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    print(json.dumps(dict(folder=str(folder),rebuilt=generation,files=len(files))))
    return True


def verify(folder,expected=None,*,distribution=False,rebuild=False):
    _member(folder,directory=True)
    manifest = _member(folder/'manifest.json').read_bytes()
    if b'\r' in manifest or manifest.startswith(b'\xef\xbb\xbf'):
        raise ValueError('manifest must be UTF-8 LF without BOM')
    data = json.loads(manifest.decode('utf-8'), object_pairs_hook=_unique)
    required = {'domain','size','profiles','spatial_only','files','generation'}
    if not isinstance(data,dict) or set(data)!=required:
        raise ValueError('invalid LUT manifest keys')
    generation = data['generation']
    if not isinstance(generation,str) or not re.fullmatch(r'\.generation-[a-zA-Z0-9_-]+',generation):
        raise ValueError('invalid LUT generation')
    if rebuild:
        rebuild_missing(folder)
    active = _member(folder/generation,directory=True)
    if _member(active/'manifest.json').read_bytes()!=manifest:
        raise ValueError('manifest snapshot mismatch')
    rich = folder.name == 'rich'
    profiles = bake_luts.profiles_for(rich=rich)
    files = set(profiles)
    if (len(files)!=37 or not isinstance(data['files'],dict)
            or set(data['files'])!=files or files!={p.name for p in folder.glob('*.cube')}
            or data['size']!=bake_luts.N or data['domain']!='sRGB'
            or data['spatial_only']!=bake_luts.SPATIAL_ONLY):
        raise ValueError('invalid LUT inventory or domain')
    if not isinstance(data['profiles'],dict) or set(data['profiles'])!=files:
        raise ValueError('invalid LUT profile names')
    for name,profile in profiles.items():
        if json.dumps(data['profiles'][name],sort_keys=True)!=json.dumps(profile,sort_keys=True):
            raise ValueError('profile mismatch '+name)
    entries = files | {'manifest.json'}
    if {p.name for p in active.iterdir()} != entries:
        raise ValueError('invalid active snapshot inventory')
    if distribution:
        # A development tree may have history. A release must contain only
        # the two active snapshots and their live copies.
        allowed = entries | {generation}
        if not rich:
            _member(folder/'rich',directory=True)
            allowed.add('rich')
        if {p.name for p in folder.iterdir()} != allowed:
            raise ValueError('extra or missing distribution entries in '+str(folder))
    for name,digest in data['files'].items():
        blob = _member(folder/name).read_bytes()
        header = (f'TITLE "{Path(name).stem}"\nLUT_3D_SIZE {bake_luts.N}\n'
                  'DOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n').encode('ascii')
        if b'\r' in blob or not blob.startswith(header) or not blob.endswith(b'\n') or blob.count(b'\n')!=bake_luts.N**3+4:
            raise ValueError('expected complete LF cube '+name)
        if hashlib.sha256(blob).hexdigest()!=digest or blob!=_member(active/name).read_bytes():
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
    parser.add_argument("--rebuild-missing",action="store_true",
                        help="rebuild a missing active snapshot from SHA-verified flat files (git clone)")
    parser.add_argument("--distribution",action="store_true",
                        help="also require LF and exactly the two active snapshots in the package")
    args=parser.parse_args()
    folders=[]
    live=bake_luts.OUT
    with tempfile.TemporaryDirectory() as tmp:
        for rich in (False,True):
            sub='rich' if rich else ''
            if args.rebake:
                with patch.object(bake_luts,'OUT',Path(tmp)):
                    bake_luts.bake(rich=rich)
            folders.extend(verify(live/sub,Path(tmp)/sub if args.rebake else None,distribution=args.distribution,rebuild=args.rebuild_missing))
    if args.archive_to:
        archive(live,folders,args.archive_to)


if __name__=='__main__':
    main()
