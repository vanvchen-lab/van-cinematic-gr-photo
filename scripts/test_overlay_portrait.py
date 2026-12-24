"""Regression tests for pre-grade repair, portrait coverage and spatial colour."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")

import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw
from clean_overlay import action, prepare, white_strokes
from colour_balance import face_boxes, protect_face
from grading import film_grain_field, film_head_field
from quality import tone_review
from stock_response import backlit_blue, open_daylight


class OverlayTest(unittest.TestCase):
    def test_default_keep_and_real_text(self):
        for kind in ("platform", "nickname", "icon"):
            self.assertEqual(action(kind), "clean_first")
            self.assertEqual(action(kind, True), "keep")
        for kind in ("sign", "scene", "subtitle", "none"):
            self.assertEqual(action(kind), "keep")
        with self.assertRaises(ValueError):
            action("unknown")

    def test_stroke_draft_is_local_and_protected(self):
        im = Image.new("RGB",(220,110),(23,48,64))
        draw = ImageDraw.Draw(im)
        draw.text((22,54),"sign",fill="white")
        draw.text((145,64),"@test",fill="white")
        rect = [(135,60,200,90)]
        draft = white_strokes(im,rect)
        self.assertEqual(set(draft.getdata()),{0,255})
        self.assertIsNone(draft.crop((0,0,135,110)).getbbox())
        self.assertLess(np.count_nonzero(draft),65*30//2)
        with self.assertRaises(ValueError):
            white_strokes(im,[(-5,40,155,100)])
        with self.assertRaises(ValueError):
            white_strokes(im,[(0,0,20,20)])
        with self.assertRaisesRegex(ValueError,"overlaps"):
            white_strokes(im,rect,draft)
        draw.rectangle((145,50,149,70),fill="white")
        with self.assertRaisesRegex(ValueError,"rectangle edge"):
            white_strokes(im,rect)

    def test_mask_integrity_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            src, mark, people, out, fill = [root/(k+".png") for k in
                                           ("before","mask","protected","after","candidate")]
            base = Image.new("RGB",(220,144),(62,95,134))
            draw = ImageDraw.Draw(base)
            draw.rectangle((35,17,130,88),fill=(211,152,124))
            draw.text((60,104),"FOOD 24H",fill="white")
            mask=Image.new("L",base.size)
            ImageDraw.Draw(mask).text((148,121),"@name",fill=255)
            mask=mask.point(lambda v:255 if v>90 else 0)
            mask.save(mark)
            protected=Image.new("L",base.size)
            ImageDraw.Draw(protected).rectangle((25,12,142,119),fill=255)
            protected.save(people)
            raw=base.copy()
            raw.paste("white", mask=mask)
            raw.save(src)
            original=src.read_bytes()
            original_mask=mark.read_bytes()
            # Candidate is deliberately wrong off the mark. Ignore those pixels.
            wrong=base.copy()
            ImageDraw.Draw(wrong).rectangle((0,0,120,115),fill="black")
            wrong.save(fill)
            with self.assertRaisesRegex(ValueError,"overlaps"):
                prepare(src,mark,out,mark,fill)
            self.assertFalse(out.exists())
            result=prepare(src,mark,out,people,fill)
            self.assertEqual(result["outside"],0)
            with Image.open(out) as im:
                self.assertEqual(im.tobytes(),base.tobytes())
            with self.assertRaises(ValueError):
                prepare(src,mark,out,people,fill)
            with self.assertRaises(ValueError):
                prepare(src,mark,src,people,fill)
            self.assertEqual(src.read_bytes(),original)
            self.assertEqual(mark.read_bytes(),original_mask)

    def test_local_stroke_and_bad_mask(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d)
            src,mask,dest=[d/x for x in ("src.png","mask.png","dest.png")]
            a=Image.new("RGB",(100,70),(33,58,66))
            mark=Image.new("L",a.size)
            ImageDraw.Draw(mark).ellipse((76,49,91,64),outline=255,width=2)
            a.paste("white",mask=mark)
            a.save(src)
            Image.new("L",a.size,80).save(mask)
            with self.assertRaises(ValueError):
                prepare(src,mask,dest)
            self.assertFalse(dest.exists())
            mark.save(mask)
            result=prepare(src,mask,dest)
            self.assertEqual(result["outside"],0)
            self.assertEqual(result["changed"],result["marked"])
            with Image.open(dest) as after:
                self.assertEqual(after.size,a.size)


class PortraitTest(unittest.TestCase):
    def test_secondary_scale_backprojection(self):
        im=Image.new("RGB",(960,1280),(161,134,109))
        def infer(view,kind):
            self.assertEqual(kind,"yunet")
            return [(60,90,180,210)] if view.size==(360,480) else []
        with patch("vision.infer",side_effect=infer) as detector:
            np.testing.assert_allclose(face_boxes(im),[(160,240,480,560)])
            self.assertEqual(detector.call_count,2)
        with patch("vision.infer",return_value=[(30,40,90,100)]) as detector:
            self.assertEqual(face_boxes(im),((60.,80.,180.,200.),))
            self.assertEqual(detector.call_count,1)

    def test_face_missing_is_not_zero_error(self):
        src=Image.new("RGB",(84,100),(157,109,102))
        report=dict(faces=(),skin_hints=(),rich=True)
        stream=io.StringIO()
        with contextlib.redirect_stderr(stream):
            self.assertTrue(tone_review(src,src,"canon_portrait",report=report))
            self.assertTrue(tone_review(src,src,"film_grit",report=report,bodies=[(1,2,63,99)]))
            self.assertFalse(tone_review(src,src,"film_grit",report=report))
        self.assertIn('"face_assessed": false',stream.getvalue())
        self.assertIn('face_unassessed',stream.getvalue())

    def test_print_tint_and_texture_remain(self):
        raw=np.full((18,20,3),[.73,.52,.42],np.float32)
        tint=np.float32([.02,0,-.02])
        out=protect_face("film_grit",raw,raw+tint,np.ones(raw.shape[:2],np.float32))
        change=(out-raw).mean((0,1))
        self.assertGreater(float(change[0]-change[2]),.014)
        self.assertLess(float(change[0]-change[2]),.04)
        self.assertTrue(np.allclose(protect_face("film_grit",raw,raw,np.ones(raw.shape[:2])),raw))
        def field(v):
            return film_grain_field(320,0,192,7,.76,long_edge=900,
                                    guard=np.full((192,320),v,np.float32),
                                    light=np.full((192,320),.15,np.float32))
        a,b=field(0),field(1)
        self.assertTrue(.45 < b.std()/a.std() < .76)
        self.assertLess(np.ptp(b,axis=2).mean(),.4*np.ptp(a,axis=2).mean())
        self.assertGreater(np.corrcoef(a.flatten(),b.flatten())[0,1],.8)

    def test_local_guard_does_not_cover_a_blue_background(self):
        src=np.full((380,230,3),[.43,.59,.72],np.float32)
        src[:,110:150]=[.5,.34,.31]
        mask=film_head_field((230,380),[(70,40,170,170)],0,src)
        self.assertEqual(float(mask[230,81]),0.)
        self.assertGreater(float(mask[230,126]),.15)
        self.assertEqual(float(mask[-1,126]),0.)

    def test_tile_continuity_and_no_unrelated_warm_objects(self):
        source=np.full((492,356,3),[.52,.37,.34],np.float32)
        boxes=[(121,49,215,177),(202,137,271,223)]
        whole=film_head_field((356,492),boxes,0,source)
        strips=[]
        for y in range(0,len(source),24):
            part=source[y:y+24]
            mask=film_head_field((356,492),boxes,y,part)
            strips.append(np.zeros(part.shape[:2]) if mask is None else mask)
        np.testing.assert_array_equal(whole,np.concatenate(strips))
        self.assertFalse(whole[:,:67].any())
        self.assertFalse(whole[-68:].any())
        self.assertGreater(whole[209,167],.25)

    def test_blue_above_dark_foreground_is_not_a_small_night_lamp(self):
        night=np.full((128,192,3),18,np.uint8)
        sky=night.copy()
        sky[:34]=[75,133,198]
        self.assertGreater(backlit_blue(sky),.98)
        self.assertEqual(backlit_blue(sky[::-1]),0.)
        lamp=night.copy()
        lamp[10:18,99:111]=[75,133,198]
        self.assertEqual(backlit_blue(lamp),0.)
        sky[:34]=[19,43,81]
        self.assertEqual(backlit_blue(sky),0.)
        src=np.array([[[.27,.5,.82],[.65,.49,.36],[.02,.02,.03]]],np.float32)
        ink=np.array([[[.02,.29,.38],[.58,.43,.27],[.03,.03,.03]]],np.float32)
        corrected=open_daylight(src,ink,1.,0.,"fuji_chrome")
        np.testing.assert_array_equal(corrected[:,1:],ink[:,1:])
        self.assertGreater(corrected[0,0,2]-corrected[0,0,1],.15)

    def test_white_light_cannot_qualify_a_dark_blue_wall(self):
        wall=np.full((140,180,3),[46,85,142],np.uint8)
        wall[:40,:90]=[231,230,228]
        self.assertEqual(backlit_blue(wall),0.)

    def test_open_daylight_keeps_black_and_neutral(self):
        ramp=np.linspace(0.,1.,256,dtype=np.float32)[None,:,None]
        a=np.repeat(ramp,3,axis=2)
        for name in ("gr_snap","fuji_chrome"):
            b=open_daylight(a,a*.67,1.,1.,name)
            self.assertTrue(np.allclose(b[:,0],0.))
            self.assertLess(float(np.abs(np.ptp(b,axis=2)).max()),1e-6)
            self.assertGreater(float(b[0,145,1]),float(a[0,145,1])*.67)
            np.testing.assert_array_equal(open_daylight(a,a*.67,0.,0.,name),a*.67)


if __name__=="__main__":
    unittest.main()
