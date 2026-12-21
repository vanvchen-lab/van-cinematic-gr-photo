"""Reproduce the pixel-only crop stress test. Distinguish intent from visible scene."""
import argparse
import contextlib
import csv
import io
import json
from pathlib import Path
from unittest.mock import patch
from collections import Counter
from PIL import Image
import cinematic_frame as c
import matching
import vision
from accept_finish import EXTRA


def replay(root):
    labels = json.loads(Path(__file__).with_name('brand_cases.json').read_text(encoding="utf-8"))
    counts = Counter()
    import sys
    writer = csv.writer(sys.stdout)
    writer.writerow('file set format scene crop_scene recipe family trial_penalty'.split())
    with patch('vision.infer',side_effect=OSError),patch('matching.person_area',side_effect=OSError):
        for file,allowed in (labels|EXTRA).items():
            group = 'main' if file in labels else 'extra'
            with Image.open(root/file) as raw:
                src = c.working_rgb(raw,argparse.ArgumentParser())
            for fmt,f in c.FORMATS.items():
                rect = vision.choose(src,f['ratio'],[])
                with contextlib.redirect_stdout(io.StringIO()) as log,contextlib.redirect_stderr(io.StringIO()) as detail:
                    im,_ = c.compose(src,f['ratio'],'crop',min(480,rect[2]-rect[0]),.5,.5,rect)
                    scores = c.recommend(im,src,{})
                key = next(iter(scores))
                info = dict(word.split('=',1) for word in log.getvalue().split())
                trial = json.loads(detail.getvalue().split('trials=')[1].splitlines()[0])
                family = matching.PROFILES[key][0]
                writer.writerow([file,group,fmt,info['scene'],info['crop_scene'],key,family,trial[key]['loss']])
                for field,value in [('intent',info['scene']),('crop',info['crop_scene']),('family',family)]:
                    counts[group,fmt,field] += int(value in allowed)
    print(dict(counts),file=sys.stderr)
    for group,total in (("main",len(labels)),("extra",len(EXTRA))):
        for fmt in c.FORMATS:
            for field in ("intent","family"):
                if counts[group,fmt,field]!=total:
                    raise SystemExit(f"regression {group} {fmt} {field} {counts[group,fmt,field]}/{total}")


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    replay(**vars(parser.parse_args()))
