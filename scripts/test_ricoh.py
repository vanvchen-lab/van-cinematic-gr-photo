"""GR profile, vertical framing and lossless outpaint integration checks."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import cinematic_frame as c
import vision
from test_audit import run


class Ricoh(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.src = self.d / "src.png"
        self.out = self.d / "out.png"
        self.im = Image.new("RGB", (120, 181), "#8090a0")
        ImageDraw.Draw(self.im).text((32, 12), "TOP", fill="white")
        self.im.save(self.src)
        self.fmt = ["--format", "portrait195"]

    def test_recipes(self):
        rng = np.random.default_rng(13)
        im = Image.fromarray(rng.integers(256, size=(70, 90, 3), dtype="uint8"))
        self.assertEqual(len(c.RECIPES), 37)
        self.assertEqual(c.grade(im, "standard").tobytes(), im.tobytes())
        for name in c.MONO:
            a = np.asarray(c.grade(im, name, .73, hdf=.4, clarity=.3))
            self.assertFalse(np.ptp(a, axis=2).any())
        for name in c.LEGACY:
            self.assertNotEqual(c.grade(im, name).tobytes(),
                                c.grade(im, name, legacy=True).tobytes())
            ramp = Image.fromarray(np.arange(256, dtype="uint8")[None]).convert("RGB")
            a = np.asarray(c.grade(ramp, name, spatial=False), int)
            self.assertGreaterEqual(np.diff(a, axis=1).min(), 0)
        im = Image.new("RGB", (100, 100), (120,)*3)
        im.paste((140,)*3, (50, 0, 100, 100))
        a = np.asarray(c.grade(im, "hdrtone", vignette=0), int)
        self.assertGreater(a[50,50,0]-a[50,49,0], a[50,80,0]-a[50,20,0])
        self.assertEqual(c.safe_rect((1080,2340)), (54,234,1026,2153))

    def test_frame(self):
        for fmt, w in (("portrait195", 120), ("portrait20",117)):
            im = Image.new("RGB", (160,260), "orange")
            ImageDraw.Draw(im).text((60,5), "TOP", fill="blue")
            exif = Image.Exif()
            exif[274] = 6
            im.transpose(Image.Transpose.ROTATE_90).save(self.src, exif=exif)
            log = run(self.src,self.out,"--classic","--format",fmt,"--recipe","standard","--overwrite")
            self.assertIn("margins_ltrb=(0, 0, 0, 0)",log)
            x = (160-w)//2
            np.testing.assert_array_equal(Image.open(self.out), im.crop((x,0,x+w,260)))
        run(self.src,self.out,*self.fmt,"--presentation","phone","--overwrite",fail=True)
        run(self.src,self.out,*self.fmt,"--fit","pad","--overwrite")
        with Image.open(self.out) as saved:
            self.assertEqual(saved.size,(160,347))
        run(self.src,self.out,*self.fmt,"--screen-size","1080x2400","--overwrite")
        with Image.open(self.out) as saved:
            self.assertEqual(saved.size,(117,260))
        self.assertEqual(vision.choose(im,6/13,[(150,20,160,80)])[2],160)
        with self.assertRaises(ValueError):
            vision.choose(im,6/13,[(0,0,15,25),(150,20,160,80)])

    def test_sheet(self):
        log = run(self.src,self.out,*self.fmt,"--mode","preview")
        self.assertIn("recipes=37",log)
        with Image.open(self.out) as sheet:
            self.assertEqual(sheet.width,2640)
            self.assertEqual(sheet.getpixel((22,26+round((sheet.height//6-26)*.1))),
                             (255,211,107))

    def test_transposed_lines(self):
        for shift in (0, 18):
            photo = Image.new("RGB", (240, 520), "gray")
            draw = ImageDraw.Draw(photo)
            draw.line((100, 0, 100, 119), "white", 4)
            draw.line((100+shift, 120, 100+shift, 519), "white", 4)
            log = io.StringIO()
            with contextlib.redirect_stderr(log):
                c.seams(photo, 120, 400, vertical=True)
            text = log.getvalue()
            self.assertIn("stripe_cols=", text)
            if "lines=top skipped" not in text:
                self.assertIn("unmatched_x=", text)
                self.assertIn("WARNING lines=top" if shift else "OK lines=top", text)
            self.assertIn("WARNING seam=top" if shift else "OK seam=top", text)

    def test_expansion(self):
        canvas = self.d/"canvas.png"
        meta = self.d/"canvas_meta.json"
        gen = self.d/"gen.png"
        merge = ["--mode","merge","--generated",gen,"--meta",meta,"--overwrite"]
        for opts, y, h in [([],39,260), (["--top-frac",0],0,260),
                           (["--top-frac",1],79,260), (["--target-height",220],19,220)]:
            run(self.src,canvas,*self.fmt,"--mode","outpaint-canvas","--overwrite",*opts)
            m = json.loads(meta.read_text(encoding="utf-8"))
            self.assertEqual((m["version"],m["paste_y"],m["bottom_px"]),(3,y,h-181-y))
            self.assertIn(f"paste at 0,{y}",(self.d/"canvas_prompt.txt").read_text(encoding="utf-8"))
            mask = np.asarray(Image.open(self.d/"canvas_mask.png"))
            expected = np.full((h,120),255)
            expected[y:y+181] = 0
            np.testing.assert_array_equal(mask,expected)
            g = Image.new("RGB",(120,h),"#8090a0")
            g.paste(self.im,(0,y))
            g.save(gen)
            log = run(self.src,self.out,*merge)
            self.assertIn("changed_pixels=0 max_delta=0",log)
            self.assertEqual("seam=top" in log,y>0)
            self.assertEqual("seam=bottom" in log,y+181<h)
            if not opts:
                log = run(self.out,self.d/"final.png",*self.fmt,"--width",60,"--seam-meta",meta)
                self.assertIn("graded_seam_axis=y span=(20, 110)",log)
                g.paste("white",(0,0,120,y))
                g.save(gen)
                self.assertIn("WARNING seam=top",run(self.src,self.out,*merge,fail=True))
                g.paste(self.im,(0,y+2))
                g.save(gen)
                run(self.src,self.out,*merge,fail=True)
            meta.write_text(json.dumps(dict(m,top_px=y+1)), encoding="utf-8")
            run(self.src,self.out,*merge,fail=True)
        Image.new("RGB",(80,260),"orange").save(self.src)
        run(self.src,canvas,*self.fmt,"--mode","outpaint-canvas","--overwrite")
        self.assertEqual(json.loads(meta.read_text(encoding="utf-8"))["left_px"],20)
        Image.new("RGB",(120,260),"orange").save(gen)
        self.assertIn("seam=left",run(self.src,self.out,*merge))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("optimized Python disables assertions")
    unittest.main(verbosity=2)
