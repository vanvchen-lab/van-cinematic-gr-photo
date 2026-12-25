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

    def test_transparent_or_rotated_control_images_are_rejected(self):
        from clean_overlay import read_mask
        import subprocess, sys, json
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            src,mark,after,protected,out=[d/(name+".png") for name in
                                          ("source","mark","after","protected","output")]
            base=Image.new("RGB",(100,80),(40,60,70)); before=base.copy()
            before.paste("white",(50,50,65,55));before.save(src);base.save(after)
            original=src.read_bytes()
            mask=Image.new("L",base.size);mask.paste(255,(50,50,65,55))
            mask.save(mark,transparency=255)
            with Image.open(mark) as raw:
                self.assertEqual(raw.convert("RGBA").getpixel((51,51))[3],0)
            with self.assertRaisesRegex(ValueError,"opaque"):
                prepare(src,mark,out,candidate=after)
            self.assertFalse(out.exists())
            # Standalone reinspection must not certify the same invalid mask.
            command=[sys.executable,"-B",str(Path(__file__).with_name("inspection.py")),
                     str(src),str(after),str(mark)]
            def failed(command, reason):
                result=subprocess.run(command,capture_output=True,text=True)
                self.assertEqual(result.returncode,2)
                self.assertIn(reason,result.stderr)
                event=next(json.loads(row.partition("=")[2]) for row in result.stderr.splitlines()
                           if row.startswith("result_json="))
                self.assertEqual(event["state"],"failed")
                self.assertFalse(out.exists())
            cleanup=[sys.executable,"-B",str(Path(__file__).with_name("clean_overlay.py")),
                     str(src),"--mask",str(mark),"--candidate",str(after),"-o",str(out)]
            failed(command,"opaque")
            failed(cleanup,"opaque")
            for bad in (mask.convert("RGBA"),mask.convert("P")):
                bad.save(mark)
                failed(command,"binary L mask")
                failed(cleanup,"aligned L PNG")
            # Opaque L is still supported and default kind is clean_first.
            mask.save(mark)
            exif=Image.Exif();exif[274]=3;mask.save(protected,exif=exif)
            with self.assertRaisesRegex(ValueError,"orientation"):
                read_mask(protected,base.size)
            mask.save(protected,transparency=0)
            with self.assertRaisesRegex(ValueError,"opaque"):
                prepare(src,mark,out,protected,candidate=after)
            self.assertFalse(out.exists())
            result=subprocess.run(cleanup,capture_output=True,text=True,check=True)
            report=json.loads(result.stdout)
            self.assertEqual(report["action"],"clean_first")
            self.assertEqual(report["changed"],75)
            self.assertEqual(report["outside"],0)
            with Image.open(out) as raw:
                self.assertEqual(raw.tobytes(),base.tobytes())
            result=subprocess.run(command,capture_output=True,text=True,check=True)
            self.assertEqual(json.loads(result.stdout)["outside"],0)
            self.assertEqual(src.read_bytes(),original)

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


class PrintPipelineTest(unittest.TestCase):
    def test_body_only_records_faces_without_applying_a_face_layer(self):
        from grading import grade
        from safeguards import narrow_bands
        im=Image.new("RGB",(196,139),(192,143,109))
        im.paste((60,69,81),(62,37,130,59))
        face=((60,20,137,94),)
        body=((.16,.01,.88,.98),)
        cache={}
        for rich in (True,False):
            for grain in (0.,1.):
                opts=dict(rich=rich,grain_scale=grain,vignette=0)
                report={}
                expected=grade(im,"film_grit",faces=(),skin_hints=body,**opts)
                with patch("grading.film_head_field",side_effect=AssertionError("masked face")):
                    done=grade(im,"film_grit",faces=face,report=report,skin_hints=body,**opts)
                    with narrow_bands(True),patch("grading.face_boxes",return_value=face):
                        hinted=grade(im,"film_grit",face_hints=((.1,.1,.35,.5),),
                                     skin_hints=body,masks=cache,**opts)
                self.assertEqual(report["faces"],face)
                self.assertEqual(report["film_portrait"],"body_only")
                self.assertEqual(report["body_hand_regions"],1)
                np.testing.assert_array_equal(done,expected)
                np.testing.assert_array_equal(hinted,expected)
                self.assertNotEqual(done.tobytes(),grade(im,"film_grit",faces=face,**opts).tobytes())
                with_face=grade(im,"film_grit",faces=face,skin_hints=body,
                                film_portrait="body_face",**opts)
                self.assertNotEqual(done.tobytes(),with_face.tobytes())
        a=grade(im,"canon_portrait",faces=face,rich=True)
        b=grade(im,"canon_portrait",faces=(),rich=True)
        self.assertNotEqual(a.tobytes(),b.tobytes())
        with self.assertRaises(ValueError):
            grade(im,"film_grit",faces=face,film_portrait="unknown")

    def test_no_body_warning_without_automatic_face_replacement(self):
        from grading import grade
        im=Image.new("RGB",(124,80),(170,122,99))
        report={}
        im2=grade(im,"film_grit",faces=[(12,20,68,70)],report=report,rich=True)
        np.testing.assert_array_equal(im2,grade(im,"film_grit",faces=(),rich=True))
        log=io.StringIO()
        with contextlib.redirect_stderr(log):
            self.assertTrue(tone_review(im,im2,"film_grit",report=report))
        self.assertIn("no_body_hand_support",log.getvalue())
        self.assertIn('"face_assessed": true',log.getvalue())

    def test_silver_energy_seed_and_seams(self):
        weights=np.float32([.213,.715,.072])
        for edge in (600,2400,6000):
            def field(a,b):
                return film_grain_field(224,a,b,7,.76,long_edge=edge,
                            light=np.full((b-a,224),.34,np.float32))
            f=field(0,160)
            np.testing.assert_array_equal(f,np.concatenate([field(0,39),field(39,160)]))
            y=f@weights
            ratio=(f-y[...,None]).std()/y.std()
            self.assertTrue(.16<ratio<.26)
            self.assertTrue(.96<y.std()<1.06)
            h=np.corrcoef(y[:,1:].ravel(),y[:,:-1].ravel())[0,1]
            v=np.corrcoef(y[1:].ravel(),y[:-1].ravel())[0,1]
            self.assertLess(abs(h-v),.04)
            self.assertTrue(.32<h<.60)

    def test_print_body_and_hand_paths(self):
        from decision import print_options
        from protection import print_body_hints
        src=Image.new("RGB",(200,100),(171,93,69))
        people=[(20,10,120,90)]
        with patch("matching.person_area") as model, patch("vision.infer",return_value=[]):
            got,ok=print_body_hints(src,{"review_bodies":people})
            model.assert_not_called()
            self.assertTrue(ok)
            self.assertEqual(got,((.1,.1,.6,.9),))
        opts={"rich":True}
        self.assertEqual(print_options(src,"film_grit",opts,people)["skin_hints"],got)
        self.assertIs(print_options(src,"gr_snap",opts,people),opts)
        self.assertNotIn("skin_hints",opts)
        with patch("matching.person_area",side_effect=OSError("offline")),patch(
                "vision.infer",return_value=[(126,42,158,65)]),contextlib.redirect_stderr(io.StringIO()):
            hands,ok=print_body_hints(src,{})
            self.assertFalse(ok)
            self.assertEqual(len(hands),1)
            self.assertLess(hands[0][0],126/200)
        with patch("vision.infer",side_effect=ImportError),contextlib.redirect_stderr(io.StringIO()):
            selection={"review_bodies":people}
            self.assertEqual(print_body_hints(src,selection),(got,True))
            self.assertTrue(selection["print_hand_unavailable"])

    def test_structure_both_axes_and_body_review(self):
        from quality import film_review
        source=Image.new("RGB",(120,120),(27,27,27))
        source.paste((89,89,89),(0,48,120,96))
        blank=Image.new("RGB",source.size,(36,36,36))
        for im in (source,source.transpose(Image.Transpose.TRANSPOSE)):
            val,risks=film_review(im,blank,[])
            self.assertIn("shadow_structure",risks)
            self.assertEqual(val["shadow_faded"],1.)
            self.assertFalse(val["body_assessed"])
            self.assertNotIn("shadow_structure",film_review(im,im,[])[1])
        skin=Image.new("RGB",(120,120),(162,108,91))
        data,risk=film_review(skin,blank,[(10,10,110,110)])
        self.assertTrue(data["body_assessed"])
        self.assertIn("body_colour",risk)
        self.assertIn("body_unassessed",film_review(source,blank,[(2,2,109,109)])[1])

    def test_print_grade_not_exempt_from_review(self):
        a=Image.new("RGB",(130,130),(176,186,220))
        b=Image.new("RGB",a.size,(52,47,35))
        report=dict(faces=(),skin_hints=(),rich=True,body_detector_available=False)
        log=io.StringIO()
        with contextlib.redirect_stderr(log):
            self.assertTrue(tone_review(a,b,"film_grit",report=report))
        for key in ("print_density","diffuse_white","body_detector_unavailable"):
            self.assertIn(key,log.getvalue())

if __name__=="__main__":
    unittest.main()
