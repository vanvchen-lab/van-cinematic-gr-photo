"""Trim background leaks without removing limbs or rescuing foreign objects."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import portrait_matte as pm
from PIL import Image
m=Image.new('L',(400,300))
m.paste(255,(90,32,310,300))
m.paste(255,(324,124,360,190))
a=m.copy()
a.paste(0,(324,124,360,190)) # second subject omitted
a.paste(0,(104,32,135,53))
a.paste(255,(14,15,64,72))
a.paste(145,(89,90,90,188))
result=pm.consensus(m,a)
assert result.getpixel((116,38))==0
assert result.getpixel((337,135))==255
assert result.getpixel((50,23))==0
assert 0<result.getpixel((89,121))<255
assert pm.consensus(m,Image.new("L",m.size)) is m
assert pm.consensus(m,Image.new("L",m.size,255)) is m
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from test_audit import run
with TemporaryDirectory() as tmp,patch('vision.infer',return_value=[]),patch('matching.person_area',return_value=0):
    src,dst=[Path(tmp)/n for n in ('source.png','final.png')]
    Image.new('RGB',(360,180),(150,124,107)).save(src)
    def figure(im):
        m=Image.new("L",im.size)
        m.paste(255,(135,0,225,im.height))
        return m
    with patch("subject_colour.person_mask",side_effect=figure):
        log = run(src,dst,'--studio','--recipe','selective')
        assert 'recipe=selective' in log and dst.exists()
print('portrait matte PASS')

import numpy as np
confidence=np.zeros((200,320),np.float32)
confidence[60:100,92:200]=.92
confidence[60:100,22:54]=.96
base=Image.fromarray(np.uint8(255*(confidence>.5)))
detail=Image.new('L',base.size)
detail.paste(255,(134,60,200,100))
guide=np.asarray(base.convert('RGB'))
patched=pm.accessories(base,detail,confidence,guide)
assert patched.getpixel((112,80))>230 and patched.getpixel((32,80))==0
assert patched.info['review']
