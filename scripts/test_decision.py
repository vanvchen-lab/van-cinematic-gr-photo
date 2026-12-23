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

# A fourth candidate can enter the final three when native detail is lost.
from decision import resized_trial
wide=Image.new('RGB',(1024,512),(100,110,120))
reviewed=set()
def native_loss(im,key,**kwargs):
    if im.width<=144:
        reviewed.add(key)
        if key!='cross':
            return Image.new('RGB',im.size)
    return Image.new('RGB',im.size,(110,120,130))
ranked=shortlist(wide,dict(positive=91.,negative=90.,retro=89.,cross=88.5,flash=70.),native_loss,{})
assert set(list(ranked)[:3])<=reviewed and 'flash' not in reviewed
_,regions=resized_trial(wide,[(1,1,2,2)],{},256)
assert regions==[(0,0,1,1)]
print('native finalists and small faces PASS')

# A neutral exposure shift must not earn the full colour reward.
scene=Image.new('RGB',(60,50),(90,120,140))
light=Image.new('RGB',scene.size,(110,140,160))
look=Image.new('RGB',scene.size,(86,131,158))
assert assess(scene,look)['visible']>assess(scene,light)['visible']+.25
print('chromatic visibility PASS')

# A silhouette should not suppress colour across a sunset.
from decision import tune
dusk = Image.new('RGB',(160,120),(225,122,62))
from PIL import ImageDraw
ImageDraw.Draw(dusk).polygon([(0,32),(159,64),(159,119),(0,119)], fill=0)
def unchanged(src, key, **kwargs):
    return src
assert tune(dusk,'golden',unchanged,{'rich':True},[])['strength']==1.10
assert tune(dusk,'golden',unchanged,{},[])['strength']==.85
