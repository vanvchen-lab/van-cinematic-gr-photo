"""Deterministic process checks without model downloads."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image, ImageDraw
from test_audit import run


class Process(unittest.TestCase):
    def test_crop(self):
        with TemporaryDirectory() as root:
            src = Path(root)/"input.png"
            Image.new("RGB",(800,600),"gray").save(src)
            for height in (390,392,394,396,398,400,402,410):
                def body(im, boxes=None, **kw):
                    boxes.append((300,100,500,100+height))
                    return .15
                with self.subTest(height=height), patch("vision.infer",return_value=[]), \
                     patch("matching.person_area",body), patch("subject_colour.load_mask",side_effect=ValueError):
                    log=run(src,Path(root)/f"{height}.png","--studio","--recipe","standard")
                    self.assertEqual("pending_generation=1" in log,height>400)
                    if height<=400:
                        self.assertIn("tight_body_fit",log)

    def test_corner(self):
        from corner_hint import corners
        for x,y in [(12,12),(670,12),(12,555),(670,555)]:
            im=Image.new("RGB",(800,600),"gray")
            self.assertFalse(corners(im))
            ImageDraw.Draw(im).text((x,y),"PHOTO 2026",fill="white",font_size=18)
            before=im.tobytes()
            self.assertEqual(len(corners(im)),1)
            self.assertEqual(before,im.tobytes())

    def test_risk(self):
        import numpy as np
        from decision import outdoor_penalty
        src=Image.new("RGB",(100,100),(130,195,245))
        sky=np.ones((100,100),bool)
        self.assertGreater(outdoor_penalty("positive",src,src.point(lambda x:x*.75),sky),0)
        self.assertGreater(outdoor_penalty("sony_fl",src,Image.new("RGB",src.size,(130,225,245)),sky),0)
        for key in ("positive","sony_fl"):
            self.assertEqual(outdoor_penalty(key,src,src,sky),0)

    def test_independent_lock(self):
        with TemporaryDirectory() as root:
            src=Path(root)/"im.png"
            Image.new("RGB",(800,600),"gray").save(src)
            def body(im,boxes=None,**kw):
                boxes.append((300,100,500,496))
                return .15
            with patch("vision.infer",return_value=[]),patch("matching.person_area",body), \
                 patch("subject_colour.load_mask",side_effect=ValueError):
                for i,options in enumerate([("--format","univisium"),("--subject-rect",100,20,150,80)]):
                    log=run(src,Path(root)/f"out{i}.png","--studio","--recipe","standard",*options)
                    self.assertIn("pending_generation=1",log)

    def test_preview_width(self):
        with TemporaryDirectory() as root:
            src=Path(root)/"im.png"
            Image.new("RGB",(960,480),"gray").save(src)
            sheet=Image.new("RGB",(10,10))
            sheet.info["recipes"]=37
            with patch("vision.infer",return_value=[]),patch("matching.person_area",return_value=0), \
                 patch("pipeline.preview_sheet",return_value=sheet) as preview:
                for flag,expected in [((),440),(("--full-preview",),900)]:
                    run(src,Path(root)/f"{expected}.png","--mode","preview","--width",900,*flag)
                    self.assertEqual(preview.call_args.kwargs["width"],expected)
                    self.assertEqual(preview.call_args.kwargs["trial_width"],900)

    def test_empty_body_cache(self):
        from preview import recommend
        from protection import print_body_hints
        im=Image.new("RGB",(320,160),"gray")
        selection={"preview":True}
        with patch("matching.person_area",return_value=0) as body, patch("vision.infer",return_value=[]), \
             patch("preview.shortlist",side_effect=lambda im,scores,*a,**k:scores):
            recommend(im,None,selection)
            print_body_hints(im,selection)
            self.assertEqual(body.call_count,1)

    def test_orientation(self):
        from cli import _source_orientation
        with TemporaryDirectory() as root:
            src=Path(root)/"im.jpg"
            for tag in range(1,9):
                exif=Image.Exif()
                exif[274]=tag
                Image.new("RGB",(80,50)).save(src,exif=exif)
                self.assertEqual(_source_orientation(src),"portrait" if tag>4 else "landscape")


if __name__=="__main__":
    unittest.main()
