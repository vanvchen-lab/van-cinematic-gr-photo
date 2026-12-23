import io
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

import numpy as np
from PIL import Image

import cinematic_frame as c
import vision
from test_audit import run
from test_revision import Revision as _Base


class Fifth(unittest.TestCase):
    setUp = _Base.setUp

    def test_reused_background(self):
        import json

        run(self.src, self.canvas, "--mode", "outpaint-canvas")
        x = json.loads(self.meta.read_text(encoding="utf-8"))["paste_x"]
        with Image.open(self.canvas) as canvas:
            background = Image.new("RGB", canvas.size, (148, 128, 128))
        background.paste((129, 128, 128), (x, 0, x+self.im.width, self.im.height))
        background.save(self.gen)
        log = run(self.src, self.out, "--mode", "merge", "--generated", self.gen,
                  "--meta", self.meta)
        self.assertIn("changed_pixels=0 max_delta=0", log)
        self.assertIn("WARNING wide_band=left", log)
        self.assertIn("WARNING seam=right", log)
        with Image.open(self.out) as merged:
            np.testing.assert_array_equal(merged.crop((x, 0, x+self.im.width, self.im.height)), self.im)

    def test_rect_roundtrip(self):
        run(self.src, self.out, "--fit", "pad", "--format", "univisium", "--no-deliver-rotate")
        log = run(self.out, self.gen, "--photo-rect", 32, 6, 191, 106, "--no-deliver-rotate")
        self.assertIn("source=(159, 100)", log)
        run(self.out, self.canvas, "--photo-rect", 32, 6, 999, 106, fail=True)
        self.assertFalse(self.canvas.exists())

    def test_batch(self):
        from test_audit import batch_status
        for n in (0,23,24):
            for strict in (False, True):
                expected = "PASS" if n == 24 else ("FAIL" if strict else "PARTIAL")
                self.assertEqual(batch_status(n,24,strict),(expected,f"ran={n}",f"missing={24-n}"))

    def test_exact(self):
        a = np.arange(10000, dtype=np.int16).reshape(100, 100)
        with patch.object(np, "nonzero", side_effect=AssertionError):
            c.check_alignment(a, a.copy(), None)

    def test_border(self):
        a = Image.new("RGB", (1320, 879), (17,)*3)
        for color in (0, 14):
            frame = c.letterbox(c.pad(a, (1758,879), color), "univisium")
            self.assertEqual(c.strip_bars(frame, rect=(328,54,1648,933)).size, a.size)
        self.assertEqual(c.strip_bars(a).size, a.size)
        with self.assertRaises(ValueError):
            c.strip_bars(a, rect=(-1,0,8,9))

    def test_pad(self):
        log = run(self.src, self.out, "--format", "univisium", "--fit", "pad", "--no-deliver-rotate")
        im = Image.open(self.out)
        self.assertEqual(im.getpixel((15,50)), (14,)*3)
        self.assertIn("photo_ratio=1.590", log)
        self.assertIn("margins_ltrb=(32, 6, 33, 6)", log)

    def test_limit(self):
        self.assertIn("0..32768", run(self.src, self.out, "--bar-scale", 32769, fail=True))

    def test_bands(self):
        def check(a, gaps=None):
            log = io.StringIO()
            with redirect_stderr(log), patch.object(vision,"lines",return_value=(1,gaps or [])):
                c.seams(Image.fromarray(a),160,160)
            return log.getvalue()
        a = np.full((128,320,3),100,np.uint8)
        a[:,:,0] = np.linspace(0,240,320)
        self.assertNotIn("WARNING",check(a))
        self.assertIn("WARNING seam",check(a,[32]))
        a[32:96,:,0] = np.interp(np.arange(320),[130,190],[100,121])
        self.assertIn("wide_band",check(a))
        a[:] = 100
        a[::2,:130] = 109
        self.assertIn("wide_band",check(a))


del _Base
if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("optimized Python disables assertions")
    unittest.main()
