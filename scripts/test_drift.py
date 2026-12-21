"""Low-contrast joins embedded in noise. Compare the natural slopes on both sides."""
if not __debug__:
    raise SystemExit('optimized Python disables assertions')
import numpy as np
import cinematic_frame as c
rng=np.random.default_rng(445)
texture=rng.normal(116,6,(1600,1,1))+rng.normal(0,8,(1600,32,3))
a,b=np.split(texture,2,axis=1)
assert not c.seam_metrics(a,b)[-1]
for dy in [-4,4]:
    assert c.seam_metrics(a,np.roll(b,dy,axis=0))[-1]
for i in range(40):
    a,b=np.split(rng.normal(116,8,(500,32,3)),2,axis=1)
    assert not c.seam_metrics(a,b)[-1]
print("drift PASS")
