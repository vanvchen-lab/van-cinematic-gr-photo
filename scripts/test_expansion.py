"""Two-sided and vertical multi-step restoration with previous seam validation."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from PIL import Image
from test_audit import run

for fmt in ('xpan','portrait20'):
    with TemporaryDirectory() as tmp,patch('vision.detect',return_value={k: __import__("vision").Detection("ok", []) for k in ("face","hand")}),patch('matching.person_area',return_value=0):
        folder=Path(tmp)
        source=folder/'source.png'
        Image.new('RGB',(180,180),'gray').save(source)
        opts=['--format',fmt]
        result=folder/'final.png'
        assert 'pending_generation=1' in run(source,result,*opts,'--smart-crop','--subject-rect',0,0,180,180)
        meta=folder/'final_outpaint_meta.json'
        for i in range(10):
            m=json.loads(meta.read_text(encoding="utf-8"))
            assert m['state']=='pending_generation' and len(m['history'])==i
            assert all(v<=round(u*1.60) for u,v in zip(m['original'],m['canvas']))
            gen=folder/f'gen{i}.png'
            merged=folder/f'merged{i}.png'
            Image.new('RGB',m['canvas'],'gray').save(gen)
            log=run(source,merged,'--mode','merge','--meta',meta,'--generated',gen)
            assert 'changed_pixels=0' in log
            if not m['remaining']:
                assert 'status=ready_for_grade' in log
                break
            assert 'status=next_canvas' in log
            source=merged
            canvas=folder/f'step{i}.png'
            if i==0:
                wrong=Image.open(merged).copy()
                wrong.putpixel((wrong.width//2,wrong.height//2),(0,0,0))
                wrong.save(gen)
                run(gen,canvas,'--mode','outpaint-canvas','--previous-meta',meta,fail=True)
            run(source,canvas,'--mode','outpaint-canvas','--previous-meta',meta)
            meta=folder/f'step{i}_meta.json'
        assert 1<=i<9
        log=run(merged,result,*opts,'--seam-meta',meta,'--recipe','standard')
        assert log.count('history_seam=')==i and result.is_file()
        m['history'][0]['sha256']='bad'
        meta.write_text(json.dumps(m), encoding="utf-8")
        run(merged,result,*opts,'--overwrite','--seam-meta',meta,fail=True)
print('expansion PASS')
