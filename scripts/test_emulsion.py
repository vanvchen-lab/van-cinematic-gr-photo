"""The extra finish should change the intended hues while preserving neutral ramps."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import numpy as np
from PIL import Image
import cinematic_frame as c
from emulsion import RESPONSE, develop

assert set(RESPONSE)==set(c.BRANDS)
rgb=np.array([[[.6,.25,.24],[.3,.6,.29],[.25,.48,.70],[.74,.56,.43],[.7,.7,.7]]],np.float32)
l=rgb@np.array([.213,.715,.072],np.float32)
skin=np.array([[0,0,0,1,0]],np.float32)
z=rgb-l[...,None]
results={}
for k in RESPONSE:
    t,ch=develop(k,rgb,l,skin,l.copy(),z.copy())
    assert np.isfinite(ch).all() and abs(t[0,-1]-l[0,-1])<.025
    assert np.ptp(ch[0,-1])<1e-5
    assert np.max(abs(ch[0,-2]-z[0,-2]))<.022
    results[k]=t[...,None]+ch
assert np.ptp(results['gr_snap'][0,0])>np.ptp(results['gr_mist'][0,0])
assert results['gr_snap'][0,0].mean()<results['gr_mist'][0,0].mean()
assert results['fuji_chrome'][0,2].mean()<results['fuji_reala'][0,2].mean()
assert results['canon_portrait'][0,3].mean()>results['canon_detail'][0,3].mean()
assert np.ptp(results['sony_vv2'][0,1])>np.ptp(results['sony_in'][0,1])
# Distinguish airy blue daylight on SH from denser, warm EOS portraits.
assert results['sony_sh'][0,2].mean() - results['canon_portrait'][0,2].mean() > .038
assert np.ptp(results['canon_portrait'][0,0])>np.ptp(results['sony_sh'][0,0])+.02
print('emulsion PASS')
