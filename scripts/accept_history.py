"""Withhold real side strips as ground truth for successive expansion rounds."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import json
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from pathlib import Path
from photo_input import open_photo
from PIL import Image,ImageOps
from test_audit import run


def replay(path,fmt):
    with TemporaryDirectory() as tmp,patch('vision.infer',return_value=[]),patch('matching.person_area',return_value=0):
        d=Path(tmp)
        src=d/'input.png'
        result=d/'result.png'
        with open_photo(path) as source:
            ref=ImageOps.exif_transpose(source).convert('RGB')
        ref=ImageOps.fit(ref,(798,300) if fmt=="xpan" else (270,600))
        side=min(ref.size)
        x,y=[(v-side)//2 for v in ref.size]
        ref.crop((x,y,x+side,y+side)).save(src)
        log=run(src,result,'--smart-crop','--format',fmt,'--subject-rect',0,0,side,side)
        assert 'pending_generation=1' in log
        meta=d/'result_outpaint_meta.json'
        for step in range(8):
            data=json.loads(meta.read_text(encoding="utf-8"))
            x-=data['paste_x']
            y-=data['paste_y']
            # Odd rounding remainders must be balanced globally.
            w,h=data['canvas']
            generated=d/f'gen{step}.png'
            ref.crop((x,y,x+w,y+h)).save(generated)
            merged=d/f'merged{step}.png'
            log=run(src,merged,'--mode','merge','--generated',generated,'--meta',meta)
            assert 'changed_pixels=0' in log
            if not data['remaining']:
                break
            src=merged
            run(src,d/f'next{step}.png','--mode','outpaint-canvas','--previous-meta',meta)
            meta=d/f'next{step}_meta.json'
        assert Image.open(merged).tobytes()==ref.tobytes(),(path,x,y)
        log=run(merged,result,'--format',fmt,'--seam-meta',meta,'--recipe','gr_snap','--finish','--width',240)
        assert log.count('history_seam=')==step
        assert log.count("native_history=")==(step if 240/ref.width<.60 else 0)
        print(path.name,fmt,step+1,'rounds PASS',flush=True)


if __name__=='__main__':
    for path in sys.argv[1:]:
        for fmt in ('xpan','portrait20'):
            replay(Path(path),fmt)
