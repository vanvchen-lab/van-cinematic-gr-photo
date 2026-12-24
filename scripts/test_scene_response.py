"""Scene-aware print, detector evidence and recipe invariants."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")

import contextlib
import io
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import grading
import matching
import protection
import stock_response as stock
from recipes import MONO
from safeguards import narrow_bands


class SceneResponse(unittest.TestCase):
    def test_density_recovers_added_loss_only(self):
        x=np.broadcast_to(np.linspace(0,1,513,dtype=np.float32)[None,:,None],(2,513,3))
        ink=x*.56+.09
        for support in (None, np.ones(x.shape[:2],np.float32)):
            y=stock.print_density(x,ink,1.,.95,support)
            self.assertGreaterEqual(float(np.min(np.diff(y[...,0],axis=1))),0.)
            self.assertTrue(np.all(y>=ink))
            self.assertTrue(np.all(y<=np.maximum(ink,x)+1.e-6))
            self.assertGreater(float(y[0,180,0]-ink[0,180,0]),.012)
            np.testing.assert_array_equal(y[:,0],ink[:,0])
            np.testing.assert_array_equal(ink,stock.print_density(x,ink,0.,1.,support))

    def test_flat_neutral_does_not_reveal_body_rectangle(self):
        im=Image.new("RGB",(192,124),(136,136,136))
        im.paste("black",(0,0,192,18))
        im.paste("white",(0,105,192,124))
        a=np.asarray(grading.grade(im,"film_grit",rich=True,faces=(),grain_scale=0,vignette=0))
        b=np.asarray(grading.grade(im,"film_grit",rich=True,faces=(),grain_scale=0,vignette=0,
                                   skin_hints=((.24,.15,.72,.85),)))
        np.testing.assert_array_equal(a[50:76],b[50:76])

    def test_blue_hue_and_gamut(self):
        a=np.array([[[.27,.5,.82],[.72,.51,.32],[.10,.10,.10]]],np.float32)
        b=np.array([[[.28,.35,.31],[.67,.46,.24],[.06,.06,.06]]],np.float32)
        weights=np.float32([.299,.587,.114])
        for y in (stock.print_blues(a,b),stock.scene_response("gr_mist",a,b,(0.,1.,0.),False)):
            self.assertTrue((y>=0.).all() and (y<=1.).all())
            self.assertGreater(float(y[0,0,2]-y[0,0,1]),0.)
            np.testing.assert_allclose(y@weights,b@weights,atol=2.e-6)
            np.testing.assert_array_equal(y[:,1:],b[:,1:])

    def test_scene_gates_and_shadows(self):
        a=np.full((96,80,3),27,np.uint8)
        a[:4,:6]=[144,174,223]
        self.assertEqual(stock.scene_evidence(a),(0.,0.,0.))
        self.assertEqual(stock.negative_range(a),0.)
        x=a.astype('f')/255.
        np.testing.assert_array_equal(x*.6,stock.scene_response("positive",x,x*.6,(0.,0.,0.),False))
        a[:56]=[124,170,220]
        day,air,_=stock.scene_evidence(a)
        self.assertGreater(min(day,air),.9)
        a=a.astype("f")/255.
        b=stock.scene_response("bleach",a,a*.62,(day,air,0.),False)
        self.assertGreater(float(b[2,0,1]),.48)
        self.assertLess(float(b[2,0,1]),a[2,0,1])

    def test_modes_and_strip_equivalence(self):
        im=Image.fromarray(np.random.default_rng(12).integers(2,251,(203,64,3),np.uint8))
        for key in ("film_grit","fuji_eterna","negative","cross","hdrtone","mono","hardmono","standard"):
            opts=dict(faces=(),skin_hints=((.14,.10,.78,.84),),rich=True,grain_scale=0)
            full=grading.grade(im,key,**opts)
            with narrow_bands(True):
                self.assertEqual(full.tobytes(),grading.grade(im,key,**opts).tobytes(),key)
            if key in MONO:
                self.assertFalse(np.ptp(np.asarray(full),axis=2).any())
            if key=="standard":
                self.assertEqual(im.tobytes(),full.tobytes())
        for kw in (dict(rich=False),dict(legacy=True),dict(original_gamut=True),
                   dict(rich=True,spatial=False)):
            with patch("grading.scene_evidence",side_effect=AssertionError), patch(
                    "grading.negative_range",side_effect=AssertionError):
                for key in ("gr_snap","film_grit","mono"):
                    grading.grade(im,key,faces=(),**kw)


class Evidence(unittest.TestCase):
    def test_keep_smaller_subject_and_deduplicate(self):
        people=[(2,2,180,170),(3,3,179,171),(120,12,146,69)]
        faces,hints=protection.colour_hints({},people,(0,0,200,200))
        self.assertEqual(faces,())
        self.assertEqual(len(hints),2)
        self.assertIn((.60,.06,.73,.345),hints)

    def test_ambiguous_object_keeps_crop_lock(self):
        im=Image.new("RGB",(640,640),"gray")
        def grid(person,plush):
            out=np.zeros((8400,85),np.float32)
            out[40*80+40,:6]=[0,0,np.log(24),np.log(27),1,person]
            out[40*80+40,82]=plush
            return out,(640,640)
        def check(grids):
            boxes=[]; props=[]
            with patch("matching._person_net",return_value=object()),patch(
                    "matching._detect_grid",side_effect=grids),patch(
                    "native_runtime.opencv",return_value=object()),contextlib.redirect_stderr(io.StringIO()):
                area=matching.person_area(im,boxes=boxes,props=props)
            return area,boxes,props
        a=grid(.68,.06)
        area,boxes,props=check([a,grid(.21,.03),grid(.16,.25)])
        self.assertEqual((area,boxes),(0.,[]))
        self.assertEqual(len(props),1)
        for inputs in ([a,RuntimeError("busy")],[a,grid(.88,0.)],[grid(.91,.03)],
                       [a,grid(.22,.03),grid(.22,.001)]):
            area,boxes,_=check(inputs)
            self.assertTrue(area>0 and boxes)

    def test_overlap_recheck_requires_two_independent_votes(self):
        im=Image.new("RGB",(640,640))
        primary=np.zeros((8400,85),np.float32)
        primary[0,4],primary[0,21]=1.,.75
        alt=np.zeros_like(primary)
        alt[40*80+20,:6]=[0,0,np.log(20),np.log(32),1,.34]
        def check(enabled,score):
            alt[40*80+20,5]=score
            with patch("matching._body_corroborated",return_value=enabled) as corroborate:
                boxes=[]
                with patch("matching._person_net",return_value=object()),patch(
                        "native_runtime.opencv",return_value=object()),patch(
                        "matching._detect_grid",side_effect=[(primary,(640,640)),(alt,(640,640))]):
                    matching.person_area(im,boxes=boxes)
                return boxes,corroborate.call_count
        boxes,count=check(True,.34)
        self.assertEqual((len(boxes),count),(1,1))
        self.assertGreaterEqual(boxes[0][0],399)
        self.assertLessEqual(boxes[0][2],561)
        self.assertEqual(check(False,.34),([],1))
        self.assertEqual(check(True,.09),([],0))

    def test_overlap_recheck_skips_empty_scene_and_fails_closed(self):
        im=Image.new("RGB",(180,120))
        grid=np.zeros((8400,85),np.float32)
        with patch("matching._detect_grid",side_effect=RuntimeError("unavailable")) as retry:
            self.assertIsNone(matching._occluded_person(im,grid,None,None))
            retry.assert_not_called()
            grid[0,4],grid[0,22]=1.,.8
            self.assertIsNone(matching._occluded_person(im,grid,None,None))
            retry.assert_called_once()

    def test_absent_segmentation_is_not_confirmation(self):
        with patch("subject_colour.person_mask",side_effect=ValueError("unavailable")):
            self.assertFalse(matching._body_corroborated(Image.new("RGB",(100,96)),(3,5,80,81)))


if __name__=="__main__":
    unittest.main()
