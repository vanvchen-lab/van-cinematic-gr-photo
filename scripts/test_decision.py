"""Check that scene evidence and actual rendered pixels both influence ranking."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
from PIL import Image
import numpy as np
from decision import assess, shortlist

ramp = np.tile(np.arange(40,200,dtype='uint8'),(100,1))
src = Image.fromarray(ramp).convert('RGB')
bad = np.array(src)
bad[10:22,15:32] = 0
assert assess(src,Image.fromarray(bad))['loss'] > assess(src,src)['loss']
bad = np.array(src)
bad[:,:,0] = 255
assert assess(src,Image.fromarray(bad))['channels'] > .25
calls = []
def fake(im,key,**kw):
    calls.append(key)
    return Image.new('RGB',im.size) if key=='positive' else im
scores = shortlist(src,dict(positive=91.,negative=90.,retro=80.,cross=79.,flash=75.),fake,{})
assert len(calls)==5 and next(iter(scores))=='negative'
print('decision PASS')
# Equal global means can hide reduced contrast and over-saturated colour.
flat = Image.fromarray((120+.45*(ramp.astype(float)-120)).astype('uint8')).convert('RGB')
assert assess(src,flat)['range_loss'] > assess(src,src)['range_loss']
face = Image.new('RGB',(100,100),(180,130,110))
tint = Image.new('RGB',face.size,(163,145,132))
assert assess(face,tint,[(0,0,100,100)])['skin']>assess(face,face,[(0,0,100,100)])['skin']
print("tonal quality PASS")
