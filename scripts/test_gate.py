if not __debug__:
    raise SystemExit("optimized Python disables assertions")

import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
import json
import numpy as np
from test_audit import run
from PIL import Image
import cinematic_frame as c


class Gate(unittest.TestCase):
    def test_equal_mean_colour_shift(self):
        rng = np.random.default_rng(27)
        rg = rng.integers(100,150,256,dtype=np.uint8)
        rows = np.stack((rg,255-rg,np.full_like(rg,100)),axis=1)
        data = np.repeat(rows[:,None],32,axis=1)
        self.assertEqual(c.seams(Image.fromarray(data),0,16),"ok")
        data[:,16:] = np.roll(data[:,16:],4,axis=0)
        self.assertEqual(c.seams(Image.fromarray(data),0,16),"rework")

    def test_moderate_detail(self):
        for step, expected in ((13,"minor"),(15,"rework")):
            rgb = np.full((100,32,3),128,np.uint8)
            rgb[::2,16:] += step
            self.assertEqual(c.seams(Image.fromarray(rgb),0,16),expected)

    def test_tone_review(self):
        src = Image.new("RGB", (100,100), "gray")
        dst = src.copy()
        dst.paste("black", (0,0,5,100))
        dst.paste("white", (95,0,100,100))
        self.assertEqual(c.tone_review(src, src, "test"), False)
        self.assertTrue(c.tone_review(src, dst, "test"))
        self.assertFalse(c.tone_review(dst, dst, "test"))

    def test_final_canvas_identity(self):
        with TemporaryDirectory() as folder:
            src, canvas, gen, out, meta = [Path(folder)/name for name in
                ("src.png","canvas.png","gen.png","out.png","canvas_meta.json")]
            Image.new("RGB",(264,100),"gray").save(src)
            run(src,canvas,"--mode","outpaint-canvas")
            photo = Image.new("RGB",(266,100),"gray")
            photo.save(gen)
            opts = ("--recipe","standard","--seam-meta",meta)
            data = json.loads(meta.read_text(encoding="utf-8"))
            for invalid in (dict(version=99), dict(left_px=0), dict(format="wrong"),
                            dict(sha256="wrong"), dict(paste_y=1,original=[264,99])):
                meta.write_text(json.dumps(dict(data,**invalid)), encoding="utf-8")
                run(gen,out,*opts,fail=True)
                self.assertFalse(out.exists())
            meta.write_text(json.dumps(data), encoding="utf-8")
            run(gen,out,*opts,"--width",80,fail=True)
            photo.putpixel((80,10),(123,124,125))
            photo.save(gen)
            run(gen,out,*opts,fail=True)
            meta.write_text("["*1500+"]"*1500, encoding="utf-8")
            run(gen,out,*opts,fail=True)

    def test_publication(self):
        with TemporaryDirectory() as folder:
            src, canvas, gen, out, meta = [Path(folder)/name for name in
                ("src.png","canvas.png","gen.png","out.png","canvas_meta.json")]
            Image.new("RGB",(100,100),"gray").save(src)
            run(src,canvas,"--mode","outpaint-canvas")
            x = json.loads(meta.read_text(encoding="utf-8"))["paste_x"]
            photo = Image.new("RGB",(266,100),"gray")
            opts = ("--mode","merge","--meta",meta,"--generated",gen,"--overwrite")
            photo.paste("white",(x-1,0,x,12))
            photo.save(gen)
            self.assertIn("severity=minor",run(src,out,*opts))
            saved = out.read_bytes()
            photo.paste("white",(x-1,0,x,80))
            photo.save(gen)
            self.assertIn("重扩",run(src,out,*opts,fail=True))
            self.assertEqual(out.read_bytes(),saved)
            out.unlink()
            log = run(gen,out,"--recipe","standard","--seam-meta",meta,fail=True)
            self.assertIn("severity=rework",log)
            self.assertFalse(out.exists())

    def test_gamut(self):
        im = Image.fromarray(np.random.default_rng(2).integers(256,size=(64,64,3),dtype=np.uint8))
        for name in c.RECIPES:
            before, after = [np.asarray(c.grade(im,name,spatial=False,original_gamut=v))
                             for v in (True,False)]
            if name in c.MONO:
                # The print curve now changes luminance independently of gamut.
                from unittest.mock import patch
                with patch("grading.respond",side_effect=lambda k,a,l,skin,t,ch,m:(t,ch)), \
                     patch("grading.mono_identity",side_effect=lambda k,a,t,face=None:t):
                    unchanged=np.asarray(c.grade(im,name,spatial=False))
                np.testing.assert_array_equal(before,unchanged)
                self.assertFalse(np.ptp(after,axis=2).any(),name)
                self.assertFalse(np.array_equal(after,before),name)
            elif name == "standard":
                np.testing.assert_array_equal(before,after)
            else:
                endpoint = lambda z: np.count_nonzero((z == 0) | (z == 255))
                self.assertLessEqual(endpoint(after),endpoint(before),name)

    def test_displacement(self):
        rows = np.random.default_rng(7).integers(0,256,(200,1,1),dtype=np.uint8)
        for shift, expected in [(0,"ok"),(4,"rework"),(-5,"rework")]:
            data = np.tile(rows,(1,320,3))
            data[:,160:] = np.roll(data[:,160:],shift,axis=0)
            self.assertEqual(c.seams(Image.fromarray(data),0,160),expected)

    def test_threshold(self):
        for length, expected in [(7,"ok"),(8,"minor"),(39,"minor"),(40,"rework")]:
            im = Image.new("RGB",(320,200),"gray")
            im.paste("white",(160,0,161,length))
            self.assertEqual(c.seams(im,0,160),expected)

    def test_step(self):
        for delta, expected in [(5,"ok"),(6,"minor"),(24,"minor"),(25,"rework")]:
            im = Image.new("RGB",(320,200),"gray")
            im.paste((128+delta,)*3,(160,0,320,200))
            self.assertEqual(c.seams(im,0,160),expected)
            self.assertEqual(c.seams(im.transpose(Image.Transpose.TRANSPOSE),0,160,True),expected)


if __name__ == "__main__":
    unittest.main()
