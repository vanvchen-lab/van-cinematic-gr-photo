"""Fourth audit regressions. Synthetic fixtures only."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageFilter

import cinematic_frame as c
import safeguards
import vision
from test_audit import run

ROOT = Path(__file__).resolve().parent
DOC = ROOT.parent / "references"


class Revision(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.src, self.out, self.canvas, self.gen, self.meta = [
            self.d / name
            for name in (
                "source.png",
                "out.png",
                "canvas.png",
                "gen.png",
                "canvas_meta.json",
            )
        ]
        self.im = Image.new("RGB", (159, 100), (128,) * 3)
        self.im.save(self.src)

    def create(self, *options):
        run(self.src, self.canvas, "--mode", "outpaint-canvas", "--overwrite", *options)
        return json.loads(self.meta.read_text(encoding="utf-8"))

    def merge(self, *options, fail=False):
        return run(
            self.src,
            self.out,
            "--mode",
            "merge",
            "--meta",
            self.meta,
            "--generated",
            self.gen,
            "--overwrite",
            *options,
            fail=fail,
        )

    def test01_opacity(self):
        self.create()
        for mode in ("P", "RGBA", "RGB"):
            im = Image.new(mode, (266, 100), 0 if mode == "P" else (128, 128, 128))
            if mode == "RGBA":
                im.putalpha(0)
                im.save(self.gen)
            else:
                im.save(self.gen, transparency=0 if mode == "P" else (128,) * 3)
            self.assertIn("transparent", self.merge(fail=True))
            with self.assertRaises(ValueError):
                c.verify(self.gen, self.im, 53)
        im = Image.new("RGBA", (266, 100), (128, 128, 128, 255))
        im.save(self.gen)
        self.merge()
        with Image.open(self.out) as photo:
            self.assertEqual(photo.mode, "RGB")
            self.assertNotIn("transparency", photo.info)

    def test02_depth(self):
        for ext in ("png", "tiff"):
            path = self.d / ("depth." + ext)
            Image.fromarray(np.array([[0, 256, 32768, 65535]], np.uint16)).save(path)
            self.assertIn("full-range", run(path, self.out, fail=True))
        Image.new("F", (4, 2)).save(path)
        self.assertIn("full-range", run(path, self.out, fail=True))

    def test03_budget(self):
        from types import SimpleNamespace

        tall = SimpleNamespace(width=100, height=20000)
        with patch.object(Image, "new", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                c.compose(tall, 2.66, "pad", 0, 0.5, 0.5)
            with self.assertRaises(ValueError):
                c.letterbox(self.im, "xpan", 32768)
            for size in ((53200, 20000), (8000, 6500), (8000, 5000)):
                with self.assertRaises(ValueError):
                    safeguards.budget(size)
        for opt in ("--width", "--bar-scale", "--strength"):
            run(self.src, self.out, opt, "9" * 350, fail=True)
        Image.new("RGB", (100, 20000)).save(self.src)
        self.assertIn(
            "budget", run(self.src, self.out, "--mode", "outpaint-canvas", fail=True)
        )

    def test04_blank(self):
        self.create()
        self.gen.write_bytes(self.canvas.read_bytes())
        self.assertIn("unchanged", self.merge(fail=True))
        with Image.open(self.canvas) as image:
            image.putpixel((0, 0), (10, 10, 10))
            image.save(self.gen)
        log = self.merge(fail=True)
        self.assertIn("severity=rework", log)
        self.assertFalse(self.out.exists())
        self.assertIn("WARNING manual review left near_black=99.98%", log)
        self.assertIn("WARNING manual review right near_black=100.00%", log)

    def test05_coordinates(self):
        for w, x in ((200, 20), (202, 21)):
            meta = self.create("--target-width", w)
            self.assertEqual(meta["paste_x"], x)
            with Image.open(self.d / "canvas_mask.png") as m:
                self.assertEqual(
                    np.flatnonzero(np.asarray(m)[0] == 0).tolist(),
                    list(range(x, x + 159)),
                )
        self.assertEqual(self.create("--left-frac", 1)["paste_x"], 107)

    def test06_round(self):
        self.create("--target-width", 180, "--left-frac", 0)
        text = (self.d / "canvas_prompt.txt").read_text(encoding="utf-8")
        self.assertEqual(text.count("180x100"), 2)
        for term in (
            "left 0, right 21",
            "动物",
            "animals",
            "logos",
            "Scene",
            "场景",
            "HDR",
        ):
            self.assertIn(term, text)

    def test07_contract(self):
        m = self.create("--format", "univisium", "--target-width", 180)
        Image.new("RGB", (180, 100), (128,) * 3).save(self.gen)
        self.assertIn(
            "format=univisium final_width=200 intermediate=True", self.merge()
        )
        self.assertIn("conflicts", self.merge("--format", "xpan", fail=True))
        for invalid in (
            {},
            None,
            [],
            *[
                dict(m, **{k: v})
                for k, v in (
                    ("ratio", 2.66),
                    ("paste_y", False),
                    ("left_px", -1),
                    ("paste_x", 10.0),
                    ("canvas", [180.0, 100]),
                    ("final_width", 180),
                    ("version", 1),
                    ("canvas_sha256", "bad"),
                )
            ],
        ):
            self.meta.write_text(json.dumps(invalid), encoding="utf-8")
            self.merge(fail=True)

    def test08_isoluminant(self):
        a = np.zeros((100, 159, 3), np.uint8)
        a[:] = (255, 0, 0)
        a[20:62, 70:120] = (0, 130, 0)
        im = Image.fromarray(a)
        self.assertEqual(im.convert("L").getextrema(), (76, 76))
        im.save(self.src)
        m = self.create()
        for offset in (5, 24):
            gen = Image.new("RGB", (266, 100), (255, 0, 0))
            gen.paste(im, (m["paste_x"] + offset, 0))
            gen.save(self.gen)
            log = self.merge(fail=True)
            self.assertIn("chroma", log)
            if offset == 5:
                self.assertIn("shifted", log)
            else:
                self.assertIn("manual review", log)
        for altered in (
            im.resize((149, 94)),
            Image.fromarray(np.tile(a[:, 68:72], (1, 40, 1))),
        ):
            gen = Image.new("RGB", (266, 100), (255, 0, 0))
            gen.paste(altered, (m["paste_x"], 0))
            gen.save(self.gen)
            self.assertIn("manual review", self.merge(fail=True))

    def test09_local(self):
        im = Image.new("RGB", (80, 1000), (100,) * 3)
        im.paste((180,) * 3, (0, 450, 20, 500))
        with redirect_stderr(io.StringIO()) as log:
            c.seams(im, 20, 60)
        self.assertIn("local_band=left rows=[", log.getvalue())
        self.assertIn("stripe_rows=0", log.getvalue())

    def test10_rollback(self):
        for count in (4, 15):
            files = [self.d / f"{i}.png" for i in range(count - 1)] + [self.meta]
            for operation in ("link", "replace"):
                overwrite = operation == "replace"
                if overwrite:
                    for f in files:
                        f.write_bytes(b"old")
                original = getattr(os, operation)
                calls = 0

                def fail_second(*args):
                    nonlocal calls
                    calls += 1
                    if calls == 2:
                        raise OSError("second")
                    return original(*args)

                with (
                    patch.object(os, operation, fail_second),
                    self.assertRaisesRegex(OSError, "second"),
                ):
                    with safeguards.staged(files, overwrite) as first:
                        for f in files:
                            (first.parent / f.name).write_text("{}", encoding="utf-8")
                for f in files:
                    self.assertEqual(f.exists(), overwrite)
                    if overwrite:
                        self.assertEqual(f.read_bytes(), b"old")
                        f.unlink()
        m = self.create()
        for f in m["files"]:
            self.assertEqual(
                (self.d / f).read_bytes(), (self.d / m["generation"] / f).read_bytes()
            )

    def test_rollback_transient_and_persistent_windows_locks(self):
        original = os.replace
        files = [self.out, self.canvas, self.meta]
        for persistent in (False, True):
            for f in files:
                f.write_bytes(b"original")
            retries = 0

            def locked(src, dst):
                nonlocal retries
                if dst == self.meta:
                    raise OSError("manifest rejected")
                if Path(src).name == ".old-1" and (persistent or retries < 2):
                    retries += 1
                    exc = PermissionError("sharing violation")
                    exc.winerror = 5 if persistent else 32
                    raise exc
                return original(src, dst)

            reason = "rollback incomplete" if persistent else "manifest rejected"
            with (patch.object(os, "replace", locked),
                  patch.object(safeguards.time, "sleep"),
                  self.assertRaisesRegex(OSError, reason) as error):
                with safeguards.staged(files, True) as first:
                    for f in files:
                        (first.parent / f.name).write_bytes(b"{}")
            self.assertEqual(self.out.read_bytes(), b"original")
            self.assertEqual(self.meta.read_bytes(), b"original")
            if persistent:
                self.assertEqual(retries, 6)
                self.assertIn("manifest rejected", str(error.exception.__cause__))
                self.assertIn(str(first.parent), str(error.exception))
                self.assertEqual((first.parent / ".old-1").read_bytes(), b"original")
                self.assertEqual(self.canvas.read_bytes(), b"{}")
            else:
                self.assertEqual(retries, 2)
                self.assertEqual(self.canvas.read_bytes(), b"original")
                self.assertFalse(first.parent.exists())
                self.assertFalse(list(self.d.glob(".generation-*")))

    def test11_tiles(self):
        im = Image.fromarray(
            np.random.default_rng(7).integers(256, size=(531, 155, 3), dtype=np.uint8)
        )
        opts = dict(clarity=1, drc=1, hdf=0.5)
        cache = {}
        g = c.grade(im, "positive", masks=cache, **opts)
        self.assertTrue(all(not a.flags.writeable for a in cache.values()))
        with patch("grading.EFFECT_ROWS", im.height):
            np.testing.assert_array_equal(g, c.grade(im, "positive", **opts))

    def test12_cases(self):
        cases = json.loads((ROOT / "batch.json").read_text(encoding="utf-8"))
        self.assertEqual(cases["v2-merged.jpg"], ["univisium", 1706, 853])
        for fmt, w, h in cases.values():
            self.assertEqual(round(h * c.FORMATS[fmt]["ratio"]), w)

    def test13_detectors(self):
        for broken in ("face", "hand"):

            def infer(im, kind):
                if kind == broken:
                    raise RuntimeError("corrupt")
                return [(-5, 1, 20, 30)]

            with (
                patch.object(vision, "infer", infer),
                patch.dict(os.environ, VAN_YUNET="0"),
            ):
                results = vision.detect(self.im)
            self.assertEqual(results[broken].status, "failed")
            self.assertEqual(vision.protected(results, False)[0][0], 0)
            with self.assertRaises(ValueError):
                vision.protected(results, True)
        with patch.object(vision, "infer", return_value=[]):
            self.assertEqual(vision.protected(vision.detect(self.im), True), [])
        with patch.object(vision, "infer", return_value=[(200, 0, 300, 10)]):
            self.assertEqual(vision.detect(self.im)["face"].status, "failed")
        with patch.dict(os.environ, VAN_MODEL_DIR=str(self.d)):
            run(self.src, self.out, "--smart-crop", "--require-protection", fail=True)

    def test14_domain(self):
        self.assertIn("全幅 sRGB", (ROOT.parent / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual(len(c.RECIPES), 37)
        for recipe in c.RECIPES:
            self.assertTrue((ROOT.parent / f"luts/van-{recipe}.cube").exists())

    def test15_expansion(self):
        for doc in (
            ROOT.parent / "SKILL.md",
            DOC / "style-dna.md",
            DOC / "prompt-templates.md",
        ):
            self.assertIn("双侧不可扩", doc.read_text(encoding="utf-8"))
        self.assertEqual(
            [round((r * 1600 / 900 - 1) * 100, 1) for r in (2, 2.66)], [255.6, 372.9]
        )

    def test16_recipe_docs(self):
        s = (DOC / "scene-grading.md").read_text(encoding="utf-8")
        self.assertIn(c.recipe_table(), s)
        self.assertIn("历史对照", s)
        self.assertNotIn("九配方", (DOC / "style-dna.md").read_text(encoding="utf-8"))

    def test17_grain(self):
        with patch.object(ImageFilter, "GaussianBlur", side_effect=AssertionError):
            mono = np.asarray(c.grade(self.im, "hardmono"))
        np.testing.assert_array_equal(mono[:, :, 0], mono[:, :, 2])

        def noise(v):
            im = Image.new("RGB", (256, 128), (v,) * 3)
            return np.asarray(c.grade(im, "positive", strength=0)).reshape(-1, 3)

        mid = noise(128)
        self.assertGreater(mid.std(), noise(230).std())
        self.assertTrue(0.90 < np.corrcoef(mid.T)[0, 1] < 0.999)

    def test18_options(self):
        for opt, args in (
            ("bar-scale", ("--format", "univisium")),
            ("recipe", ("--mode", "preview")),
            ("focal-x", ("--fit", "pad")),
            ("width", ("--mode", "outpaint-canvas")),
        ):
            value = {"recipe": "mono", "width": "160"}.get(opt, "0")
            log = run(self.src, self.out, *args, "--overwrite", f"--{opt}={value}")
            self.assertIn("ignored --" + opt, log)

    def test19_dependencies(self):
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                "import sys;sys.modules['PIL._imagingcms']=None;import cinematic_frame as c;assert c.SRGB is None;c.main()",
                "--help",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--mode", proc.stdout)
        with patch("colour_io.SRGB", None):
            self.assertIn("LittleCMS", run(self.src, self.out, fail=True))
        with patch.dict(os.environ, VAN_MODEL_DIR=str(self.d)):
            self.assertEqual(vision.models(), self.d)

    def test21_invalid_embedded_icc(self):
        import struct
        import zlib

        png = self.src.read_bytes()
        for content in (zlib.compress(b""), b"truncated"):
            data = b"sRGB\0\0" + content
            chunk = b"iCCP" + data
            marker = (
                struct.pack(">I", len(data))
                + chunk
                + struct.pack(">I", zlib.crc32(chunk))
            )
            self.src.write_bytes(png[:33] + marker + png[33:])
            self.assertIn("invalid empty ICC", run(self.src, self.out, fail=True))
            self.assertFalse(self.out.exists())

    def test20_optimized(self):
        for script in ROOT.glob("test_*.py"):
            proc = subprocess.run(
                [sys.executable, "-BO", str(script)], capture_output=True, text=True
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("optimized Python", proc.stderr)


def main():
    if not __debug__:
        raise SystemExit("optimized Python disables assertions")
    unittest.main(verbosity=2)


if __name__ == "__main__":
    main()
