"""Small clipped regions, compression and trial strength must influence output."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import numpy as np
from PIL import Image
from test_audit import run
import cinematic_frame as c
import decision

im=Image.new('RGB',(440,165),(190,145,115))
bad=im.copy()
bad.paste((255,150,110),(109,18,132,40))
assert c.tone_review(im,bad,'red')
assert not c.tone_review(im,im,'clean')
rng=np.random.default_rng(19)
noisy=Image.fromarray(rng.integers(20,68,(160,320),dtype='uint8')).convert('RGB')
assert decision.source_quality(noisy)['noise']>8
block=Image.fromarray((100+22*(np.indices((160,320))[1]//8%2)).astype('uint8')).convert('RGB')
assert decision.source_quality(block)['block']>8
def demo(src,key,strength,**kwargs):
    return Image.new('RGB',src.size,'white' if strength>.86 else (201,151,125))
result=decision.tune(im,'demo',demo,{},[])
assert result['strength']<=.85
with TemporaryDirectory() as tmp:
    src,a,b,s=[Path(tmp)/(x+'.png') for x in ('test','first','second','sheet')]
    noisy.resize(im.size).save(src)
    opts=['--recipe','auto','--auto-strength']
    log=run(src,a,*opts)
    choice=re.search(r'recipe=(\w+)(?:\s|$)',log)
    selected=re.search(r'auto_strength=([\d.]+) grain_scale=([\d.]+)',log)
    assert selected and choice and float(selected[2])<=1,log
    run(src,b,'--recipe',choice[1],'--strength',selected[1],'--grain',selected[2])
    assert Image.open(a).tobytes()==Image.open(b).tobytes()
    assert selected[0] in run(src,s,'--mode','preview','--auto-strength')
    run(src,a,*opts,'--strength',1,'--overwrite',fail=True)
print('strength PASS')
