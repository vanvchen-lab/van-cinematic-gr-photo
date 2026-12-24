"""Behavioural tests for scene checks and multi-step studio recovery."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")

import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import colour_balance
import colour_response
import decision
import expansion
import grading
import protection
import vision
from test_audit import run
from workflow import expansion_area


class SceneTests(unittest.TestCase):
    def test_standard_is_manual_and_reference_only(self):
        a = Image.new("RGB", (110, 75), (162, 163, 164))
        with contextlib.redirect_stderr(io.StringIO()):
            scores = decision.shortlist(a, {"standard": 100., "positive": 20.,
                                           "negative": 10.}, grading.grade, {"rich": True}, [])
        self.assertEqual(set(scores), {"standard", "positive", "negative"})
        self.assertNotEqual(next(iter(scores)), "standard")
        self.assertEqual(list(scores)[-1], "standard")
        self.assertEqual(grading.grade(a, "standard", rich=True).tobytes(), a.tobytes())

    def test_all_strengths_exceed_limit(self):
        a = Image.new("RGB", (80, 64), (212, 192, 167))
        def render(probe, key, **kw):
            return Image.new("RGB", probe.size, (195, 175, 150))
        stream = io.StringIO()
        with contextlib.redirect_stderr(stream):
            result = decision.tune(a, "portrait", render, {"rich": True}, [(3, 3, 48, 61)])
        record = next(line for line in stream.getvalue().splitlines()
                      if line.startswith("WARNING strength_review="))
        info = json.loads(record.split("=", 1)[1])
        self.assertEqual(result["strength"], info["selected"])
        self.assertTrue(info["review"])
        self.assertEqual(info["fields"], ["face_highlight"])

    def test_large_cool_surfaces_do_not_change_neutral_or_red(self):
        import stock_response
        x = np.array([[[66, 138, 199], [106, 155, 64], [209, 73, 46], [67, 67, 67]]],
                     dtype=np.uint8)
        sample = np.tile(x, (80, 42, 1))
        src = sample.astype(np.float32)/255.
        support = stock_response.pigment_support(sample)
        self.assertTrue(min(support) > .9)
        quiet = stock_response.quiet_fields(src, src, support, "gr_snap")
        np.testing.assert_allclose(colour_balance.luminance(src), colour_balance.luminance(quiet), atol=1.e-6)
        np.testing.assert_array_equal(quiet[:, 2:4], src[:, 2:4])
        self.assertTrue(np.all(np.ptp(quiet[:, :2], axis=2) < np.ptp(src[:, :2], axis=2)))
        small = np.full((100, 100, 3), 100, np.uint8)
        small[5:15, :4] = x
        self.assertEqual(stock_response.pigment_support(small), (0., 0.))

    def test_strong_light_keeps_headroom_in_the_core_of_the_face(self):
        for key in ("canon_portrait", "positive", "film_grit", "alpine"):
            x = np.linspace(151, 234, 100, dtype=np.float32)[None,:,None]
            source = (x + np.float32([17., 0., -11.]))/255.
            mask = np.ones(source.shape[:2], np.float32)
            for step in (-.20, .20):
                fixed = colour_balance.protect_face(key, source, source+step, mask)
                y = (fixed-source) @ np.float32([.299,.587,.114])
                self.assertLess(np.abs(y).max()*255., 7.)
                self.assertGreater(np.diff(fixed,axis=1).min(), 0.)


    def test_highlight_relative_to_each_face(self):
        image = Image.new("RGB", (160, 90), (213, 194, 164))
        out = image.copy()
        out.paste((200, 181, 151), (74, 22, 96, 44))
        # The smaller second face needs a check of its own, even if a
        # much larger region remains unchanged.
        boxes = [(-5.3, -.5, 68.5, 102.), (74.1, 22.2, 95.9, 43.6)]
        first = decision.assess(image, out, boxes[:1])
        both = decision.assess(image, out, boxes)
        self.assertEqual(first["face_highlight"], 0.)
        self.assertAlmostEqual(both["face_highlight"], 13.)
        self.assertGreater(decision.light_cost(both), 0.)
        self.assertEqual(decision.assess(out, out, boxes)["face_highlight"], 0.)
        bright = Image.new("RGB", image.size, "white")
        self.assertEqual(decision.assess(bright, out, boxes)["face_highlight"], 0.)

    def test_relative_daylight_not_night(self):
        for start, end, check in ((200, 158, True), (60, 47, False), (24, 16, False)):
            src, out = (Image.new("RGB", (140, 90), (x,)*3) for x in (start, end))
            m = decision.assess(src, out, rich=True)
            self.assertGreater(m["mean_drop"], 15)
            self.assertEqual(decision.light_cost(m) > 0, check)

    def test_sky_does_not_use_clothing_or_yellow_walls(self):
        a = Image.new("RGB", (160, 96), (202, 172, 121))
        b = a.copy()
        a.paste((82, 134, 190), (0, 0, 80, 85))
        b.paste((110, 111, 208), (0, 0, 80, 85))
        self.assertGreater(decision.assess(a, b)["sky_hue"], 10.)
        self.assertEqual(decision.assess(a, b, bodies=[(0, 0, 80, 88)])["sky_hue"], 0.)
        self.assertEqual(decision.assess(a, a)["sky_hue"], 0.)

    def test_hue_guard_keeps_collinear_rich_separation(self):
        t = np.linspace(.12, .26, 80, dtype=np.float32)[None, :, None]
        src = .55 + t*np.float32([-.48, 0., .52])
        y = colour_balance.luminance(src)
        spread = np.ptp(src, axis=2)
        grade = .49 + 1.57*(src-y[..., None])
        fixed = colour_balance.blue_density(src, y, spread, grade)
        np.testing.assert_allclose(fixed, grade, rtol=0, atol=1.e-6)
        violet = grade + np.float32([0., -.11, 0.])
        corrected = colour_balance.blue_density(src, y, spread, violet)
        self.assertLess(np.ptp(corrected-grade, axis=2).mean(), .03)
        np.testing.assert_allclose(colour_balance.luminance(corrected),
                                   colour_balance.luminance(violet), rtol=0, atol=1.e-5)

    def test_strength_prefers_balanced_sky(self):
        image = Image.new("RGB", (128, 64), (93, 144, 190))
        def render(probe, key, strength, **kw):
            return Image.new("RGB", probe.size, (119, 129, 202)) if strength > .85 else probe
        with patch("decision.render_cost", return_value=0), contextlib.redirect_stderr(io.StringIO()):
            # Other costs are neutral, so the safety selection itself must work.
            strength = decision.tune(image, "positive", render, {"rich": True}, [])["strength"]
        self.assertIn(strength, (.70, .85))

    def test_lit_islands_without_black_lift(self):
        arr = np.full((100, 140, 3), 12, np.uint8)
        def settings(data, key):
            return colour_response.print_light(key, np.asarray(Image.fromarray(data).convert("L")), data)
        self.assertEqual(settings(arr, "gr_night")[-1], 0.)
        arr[30:41, 40:66] = (255, 211, 124)
        s = settings(arr, "gr_night")
        self.assertGreater(s[-1], .9)
        self.assertEqual(settings(arr, "portrait")[-1], 0.)
        tones = np.float32([[0., .28, 1.]])
        chroma = np.broadcast_to(np.float32([.04, -.01, -.05]), (1, 3, 3)).copy()
        def output(settings):
            return colour_response.print_curve(settings, tones, np.zeros_like(tones),
                                               tones.copy(), chroma.copy())
        off, on = output((*s[:-1], 0.)), output(s)
        for old, new in zip(off, on):
            np.testing.assert_array_equal(old[:, [0, 2]], new[:, [0, 2]])
        self.assertGreater(on[0][0, 1], off[0][0, 1])
        self.assertGreater(np.ptp(on[1][0, 1]), np.ptp(off[1][0, 1]))


class RestoreTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def test_area_and_classic_warning(self):
        self.assertFalse(expansion_area((100, 100), (250, 100), "xpan")["expansive"])
        report = expansion_area((100, 100), (266, 100), "xpan")
        self.assertEqual(report["added_ratio"], 1.66)
        self.assertAlmostEqual(report["generated_share"], 166./266, places=6)
        self.assertEqual(report["alternative"]["format"], "univisium")
        src, dest = self.folder/"src.png", self.folder/"dest.png"
        Image.new("RGB", (320, 145), "gray").save(src)
        self.assertIn("WARNING classic crop", run(src, dest, "--classic", "--recipe", "standard"))
        padded = run(src, dest, "--overwrite", "--classic", "--fit", "pad", "--recipe", "standard")
        self.assertNotIn("WARNING classic crop", padded)

    def test_invalid_metadata_and_older_tasks(self):
        meta = self.folder/"meta.json"
        for data in ({"plan": [1]}, {"task": []}, {"task": {"protect_source": "false"}},
                     {"task": {"assets": []}}, {"task": {"rich": 1}}):
            meta.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "invalid expansion"):
                expansion.read(meta)
        meta.write_text('{"task":{"protect_source":true,"protect_source":false}}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            expansion.read(meta)
        meta.write_text('{"task":{"recipe":"positive"}}', encoding="utf-8")
        self.assertNotIn("protect_source", expansion.read(meta)["task"])

    def test_restore_requires_working_detectors(self):
        image = Image.new("RGB", (100, 100), "gray")
        with patch("vision.detect", return_value={"face": vision.Detection("ok", [])}):
            with self.assertRaisesRegex(ValueError, "hand"):
                protection.restored_hints(image, (0, 0), image.size)
        detectors = {k: vision.Detection("ok", []) for k in ("hand", "face")}
        with patch("vision.detect", return_value=detectors), patch(
                "matching.person_area", side_effect=RuntimeError("failed")):
            with self.assertRaisesRegex(ValueError, "body detector"):
                protection.restored_hints(image, (0, 0), image.size)

    def test_restored_positions_across_real_canvas_steps(self):
        for fmt in ("xpan", "portrait20"):
            with self.subTest(fmt=fmt), TemporaryDirectory(dir=self.folder) as temp:
                folder = Path(temp)
                source, dest = folder/"in.png", folder/"out.png"
                Image.new("RGB", (180, 180), (151, 123, 104)).save(source)
                detections = {
                    "face": vision.Detection("ok", [(45, 10, 91, 52)],
                                             raw_faces=((48, 12, 88, 50),)),
                    "hand": vision.Detection("ok", [(82, 108, 124, 143)])}
                def people(im, *, boxes, **kw):
                    self.assertEqual(im.size, (180, 180))
                    boxes.append((40, 6, 143, 177))
                    return .54
                with patch("vision.detect", return_value=detections), patch("matching.person_area", people):
                    log = run(source, dest, "--format", fmt, "--recipe", "film_grit",
                              "--subject-rect", 0, 0, 180, 180)
                    self.assertIn("pending_generation=1", log)
                    self.assertFalse(dest.exists())
                    meta = folder/"out_outpaint_meta.json"
                    dx = dy = 0
                    for i in range(5):
                        data = expansion.read(meta)
                        self.assertIs(data["task"]["protect_source"], True)
                        self.assertNotIn("face_hints", data["task"])
                        self.assertNotIn("skin_hints", data["task"])
                        self.assertEqual(len(data["history"]), i)
                        report = expansion_area((180, 180), data["plan"]["final"], fmt)
                        for key, value in report.items():
                            self.assertEqual(data["plan"][key], value)
                        dx += data["paste_x"]
                        dy += data["paste_y"]
                        gen, merged = folder/f"gen{i}.png", folder/f"merge{i}.png"
                        Image.new("RGB", data["canvas"], (151, 123, 104)).save(gen)
                        merge = run(source, merged, "--mode", "merge", "--meta", meta,
                                    "--generated", gen)
                        self.assertIn("changed_pixels=0", merge)
                        if not data["remaining"]:
                            break
                        source = merged
                        run(source, folder/f"c{i}.png", "--mode", "outpaint-canvas", "--previous-meta", meta)
                        meta = folder/f"c{i}_meta.json"
                    self.assertGreater(i, 0)
                    self.assertFalse(data["remaining"])
                    options = ("--format", fmt, "--seam-meta", meta, "--recipe", "film_grit")
                    with patch("pipeline.grade", wraps=grading.grade) as render:
                        result = run(merged, dest, *options)
                    self.assertIn("restored_protection=1", result)
                    w, h = data["canvas"]
                    def mapped(box):
                        return tuple((v+(dx, dy)[i % 2])/(w, h)[i % 2] for i, v in enumerate(box))
                    kwargs = render.call_args.kwargs
                    np.testing.assert_allclose(kwargs["face_hints"], [mapped((48, 12, 88, 50))])
                    np.testing.assert_allclose(kwargs["skin_hints"],
                        [mapped((40, 6, 143, 177)), mapped((82, 108, 124, 143))])
                    with Image.open(dest) as image:
                        self.assertEqual(list(image.size), list(data["plan"]["output"]))
                    data["task"]["protect_source"] = "bad"
                    meta.write_text(json.dumps(data), encoding="utf-8")
                    bad = folder/"bad.png"
                    self.assertIn("protect_source", run(merged, bad, *options, fail=True))
                    self.assertFalse(bad.exists())
                    del data["task"]["protect_source"]
                    meta.write_text(json.dumps(data), encoding="utf-8")
                    with patch("pipeline.restored_hints", side_effect=AssertionError("v19")):
                        run(merged, folder/"legacy.png", *options)


if __name__ == "__main__":
    unittest.main()
