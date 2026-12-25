"""Stock-specific change, protected colours, frozen film stock and detector edges."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")

from contextlib import redirect_stderr
import hashlib
import io
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from chromatic_print import DYES, separate_dyes
from colour_balance import find_faces
from grading import grade
from recipes import RECIPES, MONO

class StockColour(unittest.TestCase):
    def test_inventory_and_independent_film_lut_hashes(self):
        self.assertEqual(set(DYES),set(RECIPES)-set(MONO)-{"standard","film_grit"})
        self.assertEqual(len(DYES),31)
        root=Path(__file__).resolve().parent.parent/"luts"
        for folder,digest in (("", "1328e0b31e5e868e67ca21e096ae8dd0ca779b61f678503333b9b6e9ef8f896f"),
                              ("rich","940d6345d570851a614062ab98fe6d2033fed2bd26e711bdb9ecb91a4902488d")):
            self.assertEqual(hashlib.sha256((root/folder/"van-film_grit.cube").read_bytes()).hexdigest(),digest)

    @staticmethod
    def dye(rgb,key,rich=False,skin=0.,face=None):
        y=.213*rgb[...,0]+.715*rgb[...,1]+.072*rgb[...,2]
        c=rgb-y[...,None]
        return c,separate_dyes(key,rgb,y,np.full_like(y,skin),y,c,rich,face)

    def test_exact_anchors_no_chromatic_drift(self):
        raw=np.float32([[[.3,.3,.3],[.99,.98,.975],[.99,.01,.05],
                         [.02,.015,.005],[212/255,159/255,127/255]]])
        for k in DYES:
            for r in (False,True):
                c,out=self.dye(raw,k,rich=r,skin=1.)
                np.testing.assert_array_equal(c,out,err_msg=k)

    def test_gain_is_luminance_orthogonal_and_stronger_at_moderate_dye(self):
        rng=np.random.default_rng(7761)
        rgb=rng.uniform(.08,.88,size=(16,33,3)).astype('f')
        probe=np.float32([[[.39,.60,.71],[.40,.61,.30],[.73,.38,.37],[.65,.53,.31]]])
        for k in DYES:
            for rich in (False,True):
                c,x=self.dye(rgb,k,rich=rich)
                z=x-c
                np.testing.assert_allclose(.213*z[...,0]+.715*z[...,1]+.072*z[...,2],0.,rtol=0,atol=1e-7,err_msg=k)
                c,x=self.dye(probe,k,rich=rich)
                self.assertGreater(float(np.ptp(x,axis=2).mean()),float(np.ptp(c,axis=2).mean()),k)
                _,f=self.dye(probe,k,rich=rich,face=np.ones(probe.shape[:2],dtype=np.float32))
                self.assertLess(float(np.abs(f-c).mean()),.11*float(np.abs(x-c).mean()),k)
                self.assertTrue(np.isfinite(x).all(),k)

    def test_low_chroma_surroundings_do_not_become_the_accent(self):
        # Same approximate hue; do not strengthen an existing beige cast
        # comparably to a real amber subject, or a dark blue wall like a sky.
        raw=np.float32([[[.43,.42,.36],[.69,.55,.31],[.17,.26,.37],[.41,.60,.73]]])
        c,x=self.dye(raw,"positive",rich=True)
        d=np.ptp(x,axis=2)-np.ptp(c,axis=2)
        self.assertLess(d[0,0],.12*d[0,1])
        self.assertLess(d[0,2],.58*d[0,3])

    def test_recipe_layer_unreachable_on_frozen_and_history_paths(self):
        image=Image.fromarray(np.random.default_rng(8).integers(0,256,(54,73,3),dtype=np.uint8))
        with patch("grading.separate_dyes",side_effect=AssertionError("frozen/private path called new dyes")):
            for key in ("standard","film_grit",*MONO):
                for rich in (False,True):
                    grade(image,key,spatial=False,rich=rich)
                    grade(image,key,faces=(),rich=rich)
            for key in ("positive","negative","bleach"):
                grade(image,key,spatial=False,legacy=True)
            for key in RECIPES:
                grade(image,key,spatial=False,original_gamut=True)

    def test_recovered_near_channel_ceiling_is_not_refilled(self):
        # Moderate saturation and lightness alone do not detect a sky with
        # B=255, or an amber reflection with R=255. Compare the complete
        # post-palette pipeline with/without the new dyes, not only floats.
        t=np.linspace(0.,1.,97,dtype=np.float32)
        choices=np.stack((
            np.stack((96+25*t,187+17*t,np.full_like(t,254)),axis=1),
            np.stack((np.full_like(t,252),145+37*t,77+28*t),axis=1),
            np.stack((np.full_like(t,2),62+18*t,102+22*t),axis=1)))
        im=Image.fromarray(np.rint(choices).astype(np.uint8))
        def noop(key,source,y,skin,tone,pigment,rich,face=None,return_room=False):
            return (pigment,np.zeros_like(y)) if return_room else pigment
        for key in ("retro","cinema_green","window","positive","fuji_velvia"):
            for rich in (False,True):
                opts=dict(rich=rich,spatial=False,grain_scale=0.)
                actual=grade(im,key,**opts)
                with patch("grading.separate_dyes",side_effect=noop):
                    original=grade(im,key,**opts)
                np.testing.assert_array_equal(actual,original,err_msg=(key,rich))

    def test_gold_is_not_untouched_skin_or_electric_blue(self):
        raw=np.float32([[[.72,.55,.32],[212/255,159/255,127/255],
                         [.95,.94,.92],[.39,.61,.81]]])
        y=.213*raw[...,0]+.715*raw[...,1]+.072*raw[...,2]
        src=raw-y[...,None];skin=np.ones_like(y)
        out,room=separate_dyes("golden",raw,y,skin,y,src,True,return_room=True)
        self.assertGreater(room[0,0],.10)
        self.assertGreater(np.ptp(out[0,0])-np.ptp(src[0,0]),.025)
        np.testing.assert_array_equal(room[0,1:],np.zeros(3,np.float32))
        np.testing.assert_array_equal(out[0,1],src[0,1])
        _,protected=separate_dyes("golden",raw,y,skin,y,src,True,
                                  face=np.ones_like(y),return_room=True)
        self.assertFalse(np.any(protected))
        # Deep end of a blue dye can reach excessive saturation while it
        # still has display headroom. It should not get a second density.
        pigment=np.float32([[[-.395,.042,.255]]])
        src_blue=np.float32([[[.305,.51,.793]]]);level=np.float32([[.47]])
        np.testing.assert_array_equal(separate_dyes("gr_snap",src_blue,level,
                          np.zeros_like(level),level,pigment,False),pigment)

    def test_static_sextant_boundary_is_continuous(self):
        t=np.linspace(-.003,.003,97,dtype=np.float32)
        ramps=np.stack((np.stack((.60+t,.60-t,np.full_like(t,.28)),axis=1),
                        np.stack((.44+t,np.full_like(t,.65),.44-t),axis=1),
                        np.stack((.51+t,np.full_like(t,.34),.51-t),axis=1)),axis=0)
        for k in DYES:
            _,bits=self.dye(ramps,k,rich=True)
            self.assertLess(float(np.max(np.abs(np.diff(bits,axis=1)))),.0007,k)

class DetectorBoxSafety(unittest.TestCase):
    def test_mixed_native_output_keeps_exact_valid_entries_only(self):
        im=Image.new("RGB",(400,220),"gray")
        valid=[(-2.25,6.125,20.,32.),(370.,175.,410.5,221.)]
        invalid=[(float("nan"),2.,9.,8.),(0.,0.,float("inf"),20.),
                 (-9.1e27,3.,-8.2e27,20.),(401.,0.,409.,20.),
                 (4.,5.,4.,30.),(5.,8.,4.,20.),(1.,0.,12.,0.),(7.,)]
        msg=io.StringIO()
        with patch("vision.infer",return_value=[valid[0],*invalid,valid[1]]) as run,redirect_stderr(msg):
            self.assertEqual(list(find_faces(im)),valid)
        self.assertEqual(run.call_count,1);self.assertIn("discarded 8 invalid",msg.getvalue())
        self.assertNotIn("-9.1",msg.getvalue())

    def test_only_invalid_initial_hit_does_not_block_existing_retries(self):
        invalid=[(float("nan"),0.,20.,30.)]
        shade=Image.new("RGB",(400,240),(20,20,20))
        with patch("vision.infer",side_effect=[invalid,invalid,[(30.,15.,75.,60.)]]) as run,redirect_stderr(io.StringIO()):
            self.assertEqual(list(find_faces(shade)),[(40.,20.,100.,80.)])
            self.assertEqual(run.call_count,3)
        with patch("vision.infer",side_effect=[invalid,[(10.,20.,60.,90.)]]) as run,redirect_stderr(io.StringIO()):
            self.assertEqual(list(find_faces(shade)),[(340.,20.,390.,90.)]);self.assertEqual(run.call_count,2)
        with patch("vision.infer",return_value=invalid),redirect_stderr(io.StringIO()):
            self.assertEqual(list(find_faces(Image.new("RGB",(256,32),"gray"))),[])

if __name__=="__main__":unittest.main()
