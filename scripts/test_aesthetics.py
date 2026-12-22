"""Framing headroom and adaptive grayscale invariants."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import numpy as np
from PIL import Image
import vision
import subject_colour as sc

photo=Image.new('RGB',(400,400),'gray')
info={}
rect=vision.choose(photo,2,[(140,101,260,212)],report=info)
assert rect[1]<=90 and len(info["alternatives"])>=2
assert all(0<=i<=101 for i in info["alternatives"])
sample=Image.new("RGB",(300,150),(80,100,200))
sample.paste((162,142,130),(0,0,100,150))
mask=Image.new("L",sample.size)
mask.paste(255,(0,0,100,150))
a=np.asarray(sc.render(sample,mask))
assert np.ptp(a[50,10])>=29 and np.ptp(a[:,100:],axis=2).max()==0
assert np.array_equal(np.asarray(sc.render(sample,mask,original=True))[:,:100],np.asarray(sample)[:,:100])
print("aesthetics PASS")

from PIL import ImageDraw
from decision import assess
hall=Image.new("RGB",(600,400),(100,100,100))
draw=ImageDraw.Draw(hall)
for step in (40,86,118):
    for sign in (-1,1):
        mid=175+sign*step
        draw.rectangle((mid-6,20+step,mid+5,385-step//2),fill=(220,200,165))
diag={}
cut=vision.choose(hall,.75,[],report=diag)
assert abs(cut[0]+150-175)<=4,cut
assert diag["symmetry"]>.8
assert vision.choose(hall,.75,[(410,90,430,120)])[2]>=430
# Preserve two differently lit planes even when global saturation is unchanged.
light=Image.new('RGB',(120,80),(55,82,100))
light.paste((215,177,155),(0,0,120,40))
cast=light.copy()
cast.paste((100,82,55),(0,40,120,80))
assert assess(light,cast)['harmony']>assess(light,light)['harmony']+1
neutral=light.convert('L').convert('RGB')
assert assess(light,neutral)['harmony']==0
face=Image.new('RGB',(120,80),(180,140,120))
face.paste((140,100,80),(30,20,60,60))
flat=face.copy()
flat.paste((160,120,100),(30,20,90,60))
assert assess(face,flat,[(30,20,90,60)])['modelling']>1
print('symmetry, light separation and facial modelling PASS')

# Balance a group with no shared gaze. Keep individual and group boxes intact.
people=[(170,100,238,170),(326,100,394,170)]
group=Image.new('RGB',(600,400),'gray')
box=vision.choose(group,.95,people,faces=people)
assert abs((170-box[0])-(box[2]-394))<=4
assert box[0]<=170 and box[2]>=394
# Preserve soft side light without turning it into a flat wash.
planes=Image.new('RGB',(120,80),(80,84,88))
planes.paste((170,174,178),(0,0,60,80))
compressed=Image.new('RGB',planes.size,(100,104,108))
compressed.paste((150,154,158),(0,0,60,80))
assert assess(planes,compressed)['separation']>assess(planes,planes)['separation']+1
print('group balance and tonal separation PASS')

# The aesthetic cost must influence the winner, not just the trial log.
from decision import shortlist
from unittest.mock import patch
with patch("decision.render_cost",side_effect=[6.,0.]) as costs:
    ranked=shortlist(planes,{"first":92.,"second":91.},lambda im,key,**kw:im,{})
    assert next(iter(ranked))=="second" and costs.call_count==2
print("aesthetic ranking PASS")
