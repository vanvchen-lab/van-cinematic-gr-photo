"""Reproduce the pixel-only crop stress test. Distinguish intent from visible scene."""
import argparse
import contextlib
import csv
import io
import json
import hashlib
import tempfile
import os
from pathlib import Path
from unittest.mock import patch
from collections import Counter
from photo_input import open_photo
from PIL import Image
import cinematic_frame as c
import matching
import vision
from accept_finish import EXTRA


class RowCache:
    """One atomic record per image and format, tied to the test inputs."""
    def __init__(self, folder, signature):
        # Keep both full SHA-256 identifiers. Use the Windows long-path
        # namespace for the temporary file and the atomic rename together,
        # without requiring a machine-wide LongPathsEnabled policy.
        if os.name == "nt":
            absolute = os.path.abspath(folder)
            if not absolute.startswith(("\\\\?\\", "\\\\.\\")):
                if absolute.startswith("\\\\"):
                    absolute = "\\\\?\\UNC\\" + absolute[2:]
                else:
                    absolute = "\\\\?\\" + absolute
            folder = Path(absolute)
        self.folder = folder / signature
        self.folder.mkdir(parents=True,exist_ok=True)
        self.signature=signature

    def path(self, key):
        return self.folder/(hashlib.sha256(json.dumps(key).encode()).hexdigest()+'.json')

    def checksum(self, row):
        return hashlib.sha256(json.dumps([self.signature,row],allow_nan=False).encode()).hexdigest()

    def load(self, key):
        try:
            row,stamp=json.loads(self.path(key).read_text(encoding='utf-8'))
            if (isinstance(row,list) and len(row)==8 and row[:3]==key
                    and stamp==self.checksum(row) and matching.PROFILES[row[5]][0]==row[6]):
                return row
        except (OSError,ValueError,TypeError,KeyError,RecursionError):
            pass
        return None

    def save(self, row):
        payload=json.dumps([row,self.checksum(row)],allow_nan=False)
        with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
            item=Path(tmp)/'row.json'
            item.write_text(payload,encoding='utf-8')
            item.replace(self.path(row[:3]))


def measure(src, f, *, rich=True):
    rect = vision.choose(src,f['ratio'],[])
    with contextlib.redirect_stdout(io.StringIO()) as log,contextlib.redirect_stderr(io.StringIO()) as detail:
        im,_ = c.compose(src,f['ratio'],'crop',min(480,rect[2]-rect[0]),.5,.5,rect)
        selection = {}
        scores = c.recommend(im,src,selection,rich=rich)
    key = next(iter(scores))
    if key == "selective" or "mask" in selection:
        raise RuntimeError("pixel-only replay unexpectedly used a subject model")
    info = dict(word.split('=',1) for word in log.getvalue().split())
    if info.get("detector") != "pixels":
        raise RuntimeError("pixel-only replay unexpectedly used a detector")
    trial = json.loads(detail.getvalue().split('trials=')[1].splitlines()[0])
    return [info['scene'],info['crop_scene'],key,matching.PROFILES[key][0],trial[key]['loss']]


def replay(root,checkpoint=None,no_rich=False):
    cache=None
    reused=0
    if checkpoint:
        from run_tests import identity
        if checkpoint.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
            raise ValueError("keep checkpoints outside the skill")
        signature=identity(argparse.Namespace(batch=root,fixtures=None,venv_python=None,
                                              level="formats-ordinary" if no_rich else "formats-rich",strict_batch=True))
        cache=RowCache(checkpoint,signature)
    labels = json.loads(Path(__file__).with_name('brand_cases.json').read_text(encoding="utf-8"))
    counts = Counter()
    import sys
    writer = csv.writer(sys.stdout)
    writer.writerow('file set format scene crop_scene recipe family trial_penalty'.split())
    with patch('vision.infer',side_effect=OSError),patch('matching.person_area',side_effect=OSError):
        for file,allowed in (labels|EXTRA).items():
            group = 'main' if file in labels else 'extra'
            src=None
            for fmt,f in c.FORMATS.items():
                prefix=[file,group,fmt]
                row=cache.load(prefix) if cache else None
                if row is None:
                    if src is None:
                        with open_photo(root/file) as raw:
                            src=c.working_rgb(raw,argparse.ArgumentParser())
                    row=prefix+measure(src,f,rich=not no_rich)
                    if cache:
                        cache.save(row)
                else:
                    reused+=1
                writer.writerow(row)
                sys.stdout.flush()
                for field,value in [('intent',row[3]),('crop',row[4]),('family',row[6])]:
                    counts[group,fmt,field]+=int(value in allowed)
    if cache:
        print(f"verified cached rows={reused}",file=sys.stderr)
    print(dict(counts),file=sys.stderr)
    for group,total in (("main",len(labels)),("extra",len(EXTRA))):
        for fmt in c.FORMATS:
            for field in ("intent","family"):
                if counts[group,fmt,field]!=total:
                    raise SystemExit(f"regression {group} {fmt} {field} {counts[group,fmt,field]}/{total}")


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    parser.add_argument('--checkpoint',type=Path,help='reuse verified image/format results outside skill')
    parser.add_argument("--no-rich", action="store_true")
    replay(**vars(parser.parse_args()))
