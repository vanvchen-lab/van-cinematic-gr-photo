"""Perceptual colour, print response, spatial protection and grain invariants."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")

import itertools
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import grading
from matching import _low_key_lights
from safeguards import narrow_bands
import stock_response as stock


def static(rgb, key, rich=True):
    return grading.grade(np.asarray(rgb, np.float32), key, rich=rich,
                         spatial=False, _lut=True)


def frame(image, **kwargs):
    return np.asarray(grading.grade(image, "film_grit", rich=True, **kwargs))


class PrintTest(unittest.TestCase):
    def test_oklab_known_values_and_roundtrip(self):
        rng = np.random.default_rng(6)
        x = rng.random((31, 101, 3), dtype=np.float32)
        coordinates = stock.lab(x)
        result = stock.display(*coordinates)
        self.assertEqual(result.dtype, np.float32)
        np.testing.assert_allclose(result, x, rtol=0., atol=3.e-5)
        primaries = np.array([[[1, 0, 0], [1, 1, 1], [0, 0, 0]]], np.float32)
        np.testing.assert_allclose(np.stack(stock.lab(primaries), axis=2)[0],
                                   [[.6279554, .2248631, .1258463], [1, 0, 0], [0, 0, 0]],
                                   rtol=0., atol=2.e-6)

    def test_toe_shoulder_and_local_gamut(self):
        ramp = np.broadcast_to(np.arange(256)[None, :, None], (1, 256, 3))
        rgb = np.random.default_rng(2).random((17, 83, 3), dtype=np.float32) * 255
        rgb[0, :8] = list(itertools.product((0, 255), repeat=3))
        for rich in (True, False):
            film = static(ramp, "film_grit", rich)[0]
            self.assertLess(np.ptp(film, axis=1).max(), 1.e-5)
            self.assertTrue(.09 < film[0, 0] < .13)
            self.assertTrue(.85 < film[-1, 0] < .93)
            self.assertGreater(np.diff(film[:, 0]).min(), 0)
            for key in ("gr_snap", "positive", "gr_night"):
                gr = static(ramp, key, rich)[0] @ np.float32([.213, .715, .072])
                self.assertLess(gr[0], .01)
                self.assertGreater(gr[-1], .98)
                self.assertGreater(np.diff(gr[:40]).min(), 0)
                self.assertGreater(gr[125], film[125, 0])
            for key in ("gr_snap", "film_grit", "sony_fl", "fuji_velvia", "canon_portrait"):
                output = static(rgb, key, rich)
                self.assertTrue(np.isfinite(output).all())
                self.assertGreaterEqual(output.min(), 0)
                self.assertLessEqual(output.max(), 1)

    def test_pigment_ramps_and_brand_separation(self):
        t = np.linspace(0, 1, 513, dtype=np.float32)[None, :, None]
        a = np.float32([[48, 96, 166], [95, 129, 45], [130, 55, 34], [111, 84, 70]])
        b = np.float32([[179, 214, 245], [129, 175, 116], [231, 105, 44], [242, 206, 175]])
        ramps = a[:, None]*(1-t) + b[:, None]*t
        colours = {}
        for key in ("film_grit", "gr_snap", "canon_portrait", "sony_fl", "fuji_chrome"):
            y = static(ramps, key)
            self.assertLess(np.abs(np.diff(y, axis=1)).max(), .025, key)
            colours[key] = y
        for k, j in itertools.combinations(colours, 2):
            self.assertGreater(np.abs(colours[k]-colours[j]).mean(), .02, (k, j))
        self.assertGreater(np.ptp(colours["gr_snap"][2], axis=1).mean(),
                           np.ptp(colours["film_grit"][2], axis=1).mean())

    def test_low_key_sources_and_bloom(self):
        lights = np.full((90, 120), .11, np.float32)
        self.assertFalse(_low_key_lights(lights, 0.))
        lights[11:14, 11:15] = lights[54:58, 92:96] = .97
        self.assertTrue(_low_key_lights(lights, .06))
        self.assertFalse(_low_key_lights(lights, .36))
        lights[:30] = .98
        self.assertFalse(_low_key_lights(lights, 0.))
        lights[:] = .1
        lights[::12, ::11] = .99
        self.assertFalse(_low_key_lights(lights, 0.))
        base = np.full((84, 105), 194, np.uint8)
        point, glow, ring = grading.film_lights(base, 1024)
        np.testing.assert_array_equal(point, glow)
        np.testing.assert_array_equal(point, ring)
        base[:] = 18
        base[36:44, 35:45] = 250
        point, glow, ring = grading.film_lights(base, 1024)
        self.assertGreater(glow[40, 45], point[40, 45])
        self.assertGreater(ring[40, 52], glow[40, 52])

    def test_night_noise_and_nonspatial_contract(self):
        a = np.full((48, 96, 3), 52, np.uint8)
        a[:, ::2] = [44, 54, 59]
        for rich in (False, True):
            def noise(spatial):
                y = np.float32(grading.grade(Image.fromarray(a), "gr_night",
                    rich=rich, spatial=spatial, grain_scale=0, vignette=0, faces=()))
                return (y[..., 0] - y[..., 2]).std()
            self.assertLess(noise(True), noise(False))


    def test_print_shoulder_is_monotone_in_all_light_levels(self):
        # Dense sampling catches a local reversal between adjacent LUT nodes.
        t = np.linspace(0., 1., 8193, dtype=np.float32)[None, :]
        grey = np.repeat(t[..., None], 3, axis=2)
        for low_key in np.linspace(0., 1., 17):
            tone, dye = stock.film_print(grey, t, np.zeros_like(t), t, grey, None, float(low_key))
            self.assertGreater(np.diff(tone).min(), 0., low_key)
            self.assertLess(np.max(np.abs(dye)), 2.e-6)
            self.assertGreater(tone[0, -1]-tone[0, 0], .78)

    def test_practicals_depend_on_actual_light_and_retained_shadow_detail(self):
        from matching import _practical_fit
        from decision import print_lights
        y = np.broadcast_to(np.linspace(.04, .22, 120), (90, 120)).copy()
        y[12:18, 23:30] = y[76:83, 80:88] = .885
        red = np.where(y>.76, .995, y)
        blue = np.where(y>.76, .68, y)
        affinity = _practical_fit(y, red, blue, .05)
        self.assertGreater(affinity, _practical_fit(y, red, blue, 0.))
        self.assertEqual(_practical_fit(y, blue, red, .05), 0.)
        self.assertEqual(_practical_fit(np.maximum(y,.75), red, blue, .05), 0.)
        self.assertEqual(_practical_fit(np.minimum(y,.15), red, blue, .05), 0.)
        def evaluate(z):
            metrics = dict(range_loss=8., skin=2., clip_risk=5., sky=3.)
            image = lambda x: Image.fromarray(np.rint(x*255).astype("uint8")).convert("RGB")
            print_lights(image(y), image(z), metrics)
            self.assertEqual([metrics[k] for k in ("skin","clip_risk","sky")], [2.,5.,3.])
            return metrics
        self.assertLess(evaluate(.9*y+.04)["range_loss"], 3.)
        for damaged in (np.minimum(y,.55), np.where(y>.7,.92,.1), np.flipud(y)):
            self.assertEqual(evaluate(damaged)["range_loss"], 8.)
            self.assertNotIn("print_light_ratio",evaluate(damaged))

    def test_detector_failure_is_distinct_from_valid_empty_result(self):
        from colour_balance import complexion_support
        from contextlib import redirect_stderr
        import io
        im = Image.new("RGB", (172, 131), (46, 97, 124))
        im.paste((202, 153, 128),(57, 29, 115, 91))
        im.paste((118, 69, 59), (69, 45, 105, 55))
        support = complexion_support(im)
        self.assertEqual(int(support[8, 8]), 0)
        self.assertGreater(int(support[60, 70]), 180)
        wall = Image.new("RGB", im.size, (202,153,128))
        self.assertLess(int(complexion_support(wall).max()), 92)
        def draw(**kwargs):
            return frame(im,grain_scale=0, vignette=0,**kwargs)
        with patch("vision.infer", return_value=[]):
            empty = draw()
        with patch("vision.infer", side_effect=RuntimeError("broken backend")) as infer, \
                redirect_stderr(io.StringIO()):
            cache = {}
            failed = draw(masks=cache)
            np.testing.assert_array_equal(draw(masks=cache), failed)
            self.assertEqual(infer.call_count, 1)
        np.testing.assert_array_equal(draw(faces=(), face_unavailable=True), failed)
        np.testing.assert_array_equal(draw(faces=()), empty)
        self.assertLess(abs(float(failed[60,70].mean())-161.),abs(float(empty[60,70].mean())-161.))
        np.testing.assert_array_equal(failed[:10], empty[:10])
        with patch("colour_balance.complexion_support", side_effect=AssertionError):
            draw(faces=((56,26,118,95),), face_unavailable=True)
            draw(faces=(), face_unavailable=True, skin_hints=((.24,.15,.84,.85),))
            grading.grade(im, "film_grit", faces=(), face_unavailable=True, rich=False)


class SpatialTest(unittest.TestCase):
    def test_rows_seed_and_independent_grain(self):
        rgb = np.random.default_rng(12).integers(0, 256, (241, 193, 3), dtype=np.uint8)
        source = Image.fromarray(rgb)
        args = dict(faces=((30, 100, 120, 171),), skin_hints=((.12, .3, .63, .93),))
        full = frame(source, **args)
        with narrow_bands(True):
            np.testing.assert_array_equal(frame(source, **args), full)
        np.testing.assert_array_equal(frame(source, seed=7, **args), full)
        self.assertGreater((full != frame(source, seed=71, **args)).mean(), .75)
        clean = frame(source, strength=0, grain_scale=0, **args)
        np.testing.assert_array_equal(clean, rgb)
        self.assertGreater((frame(source, strength=0, **args) != rgb).mean(), .70)
        np.testing.assert_array_equal(frame(source, grain_scale=0, seed=9, **args),
                                      frame(source, grain_scale=0, seed=23, **args))

    def test_shadow_grain_is_clustered_and_highlights_quieter(self):
        def residual(level):
            source = Image.new("RGB", (360, 159), (level,)*3)
            args = dict(faces=(), vignette=0)
            return ((np.float32(frame(source, **args)) - frame(source, grain_scale=0, **args))
                    @ np.float32([.213, .715, .072]))
        shadow, high = residual(32), residual(231)
        self.assertTrue(5 < shadow.std() < 10)
        self.assertTrue(1 < high.std() < .65*shadow.std())
        for a, b in ((shadow[:, 1:], shadow[:, :-1]), (shadow[1:], shadow[:-1])):
            self.assertTrue(.20 < np.corrcoef(a.ravel(), b.ravel())[0, 1] < .70)

    def test_hints_not_baked_into_trial_cache(self):
        source = Image.new("RGB", (224, 160), (191, 140, 117))
        masks = {}
        with patch("grading.face_boxes", return_value=()):
            def draw(x, cache):
                # Exercise the opt-in face layer and its trial cache.
                return frame(source, film_portrait="body_face", face_hints=((x, .2, x+.25, .8),),
                             masks=cache, grain_scale=0, vignette=0)
            left = draw(.125, masks)
            right = draw(.625, masks)
            np.testing.assert_array_equal(right, draw(.625, {}))
            self.assertGreater(float(left[80, 56].mean()-left[80, 168].mean()), 15.)
            np.testing.assert_array_equal(left[80, 56], right[80, 168])
            self.assertLess(np.abs(np.float32(left[80, 56])-[191, 140, 117]).max(), 12)
            self.assertEqual(source.getpixel((56, 80)), (191, 140, 117))


if __name__ == "__main__":
    unittest.main()
