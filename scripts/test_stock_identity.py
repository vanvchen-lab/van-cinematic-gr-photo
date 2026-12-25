"""Current tone/dye differentiation without sacrificing printable RGB headroom."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import unittest
import numpy as np
from PIL import Image
from unittest.mock import patch
from stock_identity import SIGNATURE,tone_identity,mono_identity
from chromatic_print import DYES
from grading import grade
from recipes import RECIPES,MONO

class CurrentIdentity(unittest.TestCase):
    def test_inventory_and_no_overlays_on_frozen_or_compatibility_paths(self):
        self.assertEqual(set(SIGNATURE),set(DYES))
        im=Image.fromarray(np.random.default_rng(3).integers(0,256,(45,51,3),dtype=np.uint8))
        with (patch("grading.tone_identity",side_effect=AssertionError('unexpected tone')),
             patch("grading.mono_identity",side_effect=AssertionError('unexpected mono'))):
            for key in ('standard','film_grit'):
                for rich in (False,True):
                    grade(im,key,spatial=False,rich=rich)
            for key in RECIPES: grade(im,key,spatial=False,original_gamut=True)
            for key in ('negative','positive','bleach'):grade(im,key,spatial=False,legacy=True)
    def test_near_channel_floor_or_ceiling_prevents_refilling_recovered_colour(self):
        a=np.float32([[[25/255,57/255,84/255],[.74,.47,.18]]])
        y=.213*a[...,0]+.715*a[...,1]+.072*a[...,2];skin=np.zeros_like(y)
        tone=np.float32([[.14,.83]])
        p=np.float32([[[-.134,.018,.084],[-.20,.025,.166]]])
        for key in SIGNATURE:
            new=tone_identity(key,a,y,skin,tone,p)
            change=new-tone
            self.assertTrue(np.all(np.where(change<0,tone+p.min(2)+change,1.-tone-p.max(2)-change)>=.003))
            # At the recovered low code the darkening must be zero; at the
            # recovered high code no further highlight can be introduced.
            self.assertGreaterEqual(new[0,0],tone[0,0]-1e-7)
            self.assertLessEqual(new[0,1],tone[0,1]+1e-7)
    def test_mono_shadow_readability_and_gray_axis(self):
        ramp=np.linspace(0.,1.,256,dtype=np.float32).reshape(1,-1)
        for k in MONO:
            m=mono_identity(k,ramp,ramp)
            np.testing.assert_array_equal(m[:,0:20],ramp[:,0:20])
            np.testing.assert_array_equal(m[:,-10:],ramp[:,-10:])
            self.assertTrue(np.all(np.diff(m,axis=1)>0),k)
            out=np.asarray(grade(Image.fromarray(np.rint(ramp*255).astype('uint8')).convert('RGB'),k,spatial=False))
            self.assertFalse(np.any(np.ptp(out,axis=2)),k)
    def test_known_face_reduces_new_stock_tone_without_painting_a_face(self):
        a=np.float32([[[.55,.41,.28],[.50,.33,.21]]])
        y=.213*a[...,0]+.715*a[...,1]+.072*a[...,2];p=a-y[...,None];skin=np.ones_like(y)*.8
        for k in SIGNATURE:
            old=tone_identity(k,a,y,skin,y,p)
            face=tone_identity(k,a,y,skin,y,p,face=np.ones_like(y))
            self.assertTrue(np.all(np.abs(face-y)<=.081*np.abs(old-y)+1e-6))
    def test_print_compatible_complexion_and_large_hue_swings(self):
        from colour_balance import protect_face,luminance
        base=np.float32([[[.55,.42,.33],[.45,.35,.27],[.25,.17,.12],[.48,.49,.50]]])
        yy=luminance(base);mask=np.ones_like(yy)
        src_dye=base-yy[...,None]
        # A gentle correlated density/colour response should still be
        # present inside a face; a large cross-hue turn remains restrained.
        aligned=base-.045+.25*src_dye
        protected=protect_face("portrait",base,aligned,mask)
        self.assertTrue(np.all(np.ptp(protected-base,axis=2)<=16/255+1e-6))
        self.assertGreater(np.ptp(protected-base,axis=2)[0,0],.007)
        self.assertLess(float(luminance(protected)[0,0]),float(yy[0,0]))
        intense=base+np.float32([[[.06,-.08,.15]]])
        guarded=protect_face("portrait",base,intense,mask)
        self.assertLess(np.ptp(guarded-base,axis=2)[0,0],.035)
        # The same smooth mask is used for hands and face transitions,
        # with no second artificial cut around the face.
        zero=protect_face("portrait",base,aligned,np.zeros_like(mask))
        np.testing.assert_array_equal(zero,aligned)
        soft=protect_face("portrait",base,aligned,.5*mask)
        np.testing.assert_allclose(soft,(aligned+protected)/2,atol=1e-6)
    def test_explicit_hand_and_face_budgets_stay_distinct(self):
        from colour_balance import protect_face
        base=np.float32([[[.76,.51,.35],[.76,.51,.35],[.76,.51,.35]]])
        developed=base+np.float32([[[.075,0.,-.045]]])
        mask=np.float32([[.72,.72,.72]])
        confidence=np.float32([[0.,.5,1.]])
        both=protect_face("golden",base,developed,mask,coherent_face=confidence)
        face_only=protect_face("golden",base,developed,mask)
        hand_only=protect_face("golden",base,developed,mask,coherent_face=0.)
        np.testing.assert_array_equal(both[0,0],hand_only[0,0])
        np.testing.assert_array_equal(both[0,2],face_only[0,2])
        dye=np.ptp(both-base,axis=2)[0]
        self.assertTrue(np.all(np.diff(dye)>=0))
        self.assertLess(dye[0],dye[-1])
        # Geometrically explicit hints cannot modify the unhinted scene.
        np.testing.assert_array_equal(
            protect_face("golden",base,developed,np.zeros_like(mask),
                         coherent_face=confidence),developed)
    def test_material_recovery_reserves_recovered_source_endpoint(self):
        from stock_identity import material_recovery
        # Existing print recovered a source cyan/blue channel from 255 to
        # 254. Restoring source chromaticity must not refill that room.
        src=np.float32([[[175/255,213/255,1.],[.40,.56,.66],[.60,.58,.53]]])
        dst=np.float32([[[183/255,220/255,254/255],[.43,.65,.79],[.64,.63,.58]]])
        y=.213*src[...,0]+.715*src[...,1]+.072*src[...,2]
        for k in ("canon_land","sony_vv2","fuji_velvia","alpine"):
            out=material_recovery(k,src,dst,y,np.zeros_like(y))
            np.testing.assert_array_equal(out[0,0],dst[0,0],err_msg=k)
            self.assertTrue(np.isfinite(out).all())
    def test_recorded_deep_blue_is_not_pale_cyan_air(self):
        from stock_identity import recorded_blue_anchor,material_recovery
        src=np.float32([[[.17,.47,.80],[.60,.72,.76],[.39,.58,.25]]])
        dst=np.float32([[[.08,.34,.69],[.59,.81,.87],[.49,.70,.20]]])
        y=.213*src[...,0]+.715*src[...,1]+.072*src[...,2]
        strong=recorded_blue_anchor(src)
        self.assertGreater(strong[0,0],.97)
        self.assertLess(strong[0,1],.01)
        self.assertEqual(strong[0,2],0.)
        for k in ("canon_land","alpine","sony_fl","sony_vv2","vivid","fuji_velvia"):
            out=material_recovery(k,src,dst,y,np.zeros_like(y))
            self.assertGreater(np.ptp(out[0,0]),.975*np.ptp(dst[0,0]))
            self.assertTrue(np.isfinite(out).all())
    def test_different_identity_roles_without_uniform_boost(self):
        self.assertGreater(SIGNATURE['vivid'][0],SIGNATURE['gr_mist'][0])
        self.assertGreater(SIGNATURE['sony_vv2'][0],SIGNATURE['sony_in'][0])
        self.assertGreater(SIGNATURE['fuji_velvia'][0],SIGNATURE['fuji_eterna'][0])
        self.assertLess(SIGNATURE['canon_land'][4],SIGNATURE['canon_detail'][4])
        self.assertGreater(SIGNATURE['golden'][2],SIGNATURE['bluehour'][2])

if __name__=='__main__':
    unittest.main()
