"""Run full model framing and verify the real publication state across all formats."""
if not __debug__:
    raise SystemExit('optimized Python disables assertions')
import ast
import csv
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from photo_input import open_photo
from PIL import Image
from test_audit import run
from accept_finish import EXTRA
from cinematic_frame import FORMATS
from matching import PROFILES


def replay(root,previous=(),sample=None):
    labels=json.loads(Path(__file__).with_name('brand_cases.json').read_text(encoding="utf-8"))
    if sample and sample not in (labels|EXTRA):
        raise ValueError("unknown sample")
    done=set()
    for path in previous:
        with path.open(encoding="utf-8") as stream:
            for row in csv.DictReader(stream):
                if row['state'] not in ('saved','pending') or row['props'] not in ('1','0'):
                    raise ValueError(row)
                done.add((row['file'],row['format']))
    writer=csv.writer(sys.stdout)
    writer.writerow('file format state scene crop_scene recipe family intent family_ok look eye_count props'.split())
    for file,expected in (labels|EXTRA).items():
        if sample and file!=sample:
            continue
        for fmt in FORMATS:
            if (file,fmt) in done:
                continue
            with TemporaryDirectory() as tmp:
                out=Path(tmp)/'out.png'
                with open_photo(root/file) as raw:
                    w,h=raw.size
                    if raw.getexif().get(274,1) in (5,6,7,8):
                        w,h=h,w
                native=min(w,max(1,int(h*FORMATS[fmt]['ratio'])))
                log=run(root/file,out,'--studio',
                        '--require-protection','--rich','--finish','--format',fmt,'--width',min(native,384))
                assert 'detector hand ok' in log and ('detector face ok' in log or 'detector yunet ok' in log),log
                props='attached=' in log
                if 'pending_generation=1' in log:
                    assert not out.exists() and 'changed_pixels=0' in log
                    for suffix in ('.png','_mask.png','_prompt.txt','_meta.json'):
                        assert (Path(tmp)/('out_outpaint'+suffix)).is_file()
                    meta=json.loads((Path(tmp)/'out_outpaint_meta.json').read_text(encoding="utf-8"))
                    assert meta['format']==fmt and meta['state']=='pending_generation'
                    writer.writerow([file,fmt,'pending']+['']*8+[int(props)])
                else:
                    assert out.is_file()
                    with Image.open(out) as result:
                        result.verify()
                    rect=ast.literal_eval(re.search(r'smart_crop=(\([^)]*\))',log)[1])
                    for box in re.findall(r'(?:face|yunet|hand|body_union)=(\([^)]*\))',log):
                        l,t,r,b=ast.literal_eval(box)
                        assert rect[0]<=l<r<=rect[2] and rect[1]<=t<b<=rect[3],(rect,box)
                    from workflow import decision
                    record=decision(log)
                    scene,crop=record['scene'],record['crop_scene']
                    key=record['recipe']
                    assert key=='selective' or 'auto_strength=' in log
                    family='portrait' if key=='selective' else PROFILES[key][0]
                    report=json.loads(log.split('composition=')[1].splitlines()[0])
                    writer.writerow([file,fmt,'saved',scene,crop,key,family,int(scene in expected),
                                     int(family in expected),report['look'],report['eye_count'],int(props)])
                sys.stdout.flush()


if __name__=='__main__':
    from native_runtime import opencv
    cv2 = opencv()
    cv2.setNumThreads(1)
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("previous",type=Path,nargs="*")
    parser.add_argument("--sample",help="run one named fixture across all formats")
    args=parser.parse_args()
    replay(args.root,args.previous,args.sample)
