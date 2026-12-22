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

# A gradual focus change should retain a warning without blocking publication.
# Contrast steps at the join must still fail in either direction.
rows=np.arange(180)[:,None,None]%2
for strength in (24,32,40):
    gradual=100.+rows*np.clip(3*(np.arange(32)[None,:,None]-12),0,strength)
    sharp=100.+rows*np.where(np.arange(32)[None,:,None]<16,0,strength)
    for panel,reject in [(gradual,False),(sharp,True)]:
        for view in (panel,panel[:,::-1]):
            a,b=np.split(np.repeat(view,3,axis=2),2,axis=1)
            assert bool(c.seam_metrics(a,b)[-1])==reject
print("drift PASS")
