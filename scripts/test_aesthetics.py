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
