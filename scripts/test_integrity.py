"""End-to-end geometry, snapshot integrity and recovery boundaries."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import bake_luts
from cli import parser
from composition import _subject_context, choose
from inspection import detail_displacement
from photo_config import FORMATS
from run_tests import active_snapshots, external_assets, seam_tool
from seams import seam_metrics
from test_audit import run
from verify_luts import verify
from workflow import preflight


class DeliveryTest(unittest.TestCase):
    def test_handoff_manifest_rejects_substitutions(self):
        from accept_delivery import verify_sources,digest
        with TemporaryDirectory() as tmp:
            d=Path(tmp)
            f,g,m=d/"src.jpg",d/"other.jpg",d/"sums"
            f.write_bytes(b"original")
            m.write_text(digest(f)+"  photos/src.jpg\n",encoding="utf-8")
            verify_sources({"portrait":f},m)
            g.write_bytes(f.read_bytes())
            with self.assertRaisesRegex(ValueError,"identical bytes"):
                verify_sources({"portrait":f,"night":g},None)
            f.write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError,"manifest mismatch"):
                verify_sources({"portrait":f},m)
            m.write_bytes(m.read_bytes()*2)
            with self.assertRaisesRegex(ValueError,"ambiguous"):
                verify_sources({"portrait":f},m)

    def test_expansion_handoff_snapshot_and_exact_mask(self):
        from accept_delivery import verify_kit,digest
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            src=folder/"photo.png"
            Image.new("RGB",(140,89),(200,128,92)).save(src)
            files=[folder/("canvas"+part) for part in
                   (".png","_mask.png","_prompt.txt","_meta.json")]
            run(src,files[0],"--mode","outpaint-canvas","--format","xpan","--target-width","200")
            result=verify_kit(src,files)
            self.assertTrue(result["mask_exact"])
            snap=folder/result["generation"]
            mask,meta=files[1],files[3]
            with Image.open(mask) as m:
                wrong=m.copy()
            wrong.putpixel((0,0),255-wrong.getpixel((0,0)))
            wrong.save(mask)
            with self.assertRaisesRegex(ValueError,"generation|digest"):
                verify_kit(src,files)
            (snap/mask.name).write_bytes(mask.read_bytes())
            data=json.loads(meta.read_text(encoding="utf8"))
            data["files"][mask.name]=digest(mask)
            meta.write_text(json.dumps(data),encoding="utf8")
            (snap/meta.name).write_bytes(meta.read_bytes())
            with self.assertRaisesRegex(ValueError,"kit mask"):
                verify_kit(src,files)

    def test_four_formats_orientation_and_plan(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for fmt in FORMATS:
                ratio = FORMATS[fmt]["ratio"]
                wide = fmt in ("xpan", "univisium")
                for opts in ([(), ("--presentation", "phone")] if wide else [()]):
                    for width in ("0", "91"):
                        flags = ["--classic", "--recipe", "standard", "--format", fmt,
                                 "--width", width, *opts]
                        cli = parser()
                        src = folder/"source.png"
                        out = folder/"output.png"
                        args = cli.parse_args([str(src), "-o", str(out), *flags])
                        plan = preflight((191, 181), ratio, args)
                        w, h = plan["final"]
                        image = Image.new("RGB", (w, h), (40, 117, 93))
                        image.paste((195, 29, 33), (0, 0, 45, 39))
                        image.save(src)
                        log = run(src, out, *flags, "--overwrite")
                        with Image.open(out) as im:
                            default = im.copy()
                        self.assertEqual(default.size, plan["output"])
                        self.assertIn("deliver_rotate=" + ("yes" if wide else "no"), log)
                        args.deliver_rotate = False
                        plan = preflight((191, 181), ratio, args)
                        run(src, out, *flags, "--no-deliver-rotate", "--overwrite")
                        with Image.open(out) as manual:
                            self.assertEqual(manual.size, plan["output"])
                            expected = manual.transpose(Image.Transpose.ROTATE_270) if wide else manual
                            np.testing.assert_array_equal(default, expected)

    def test_original_size_rounding_and_xpan_bar_override(self):
        args = parser().parse_args(["a", "-o", "b", "--format", "portrait20", "--width", "90"])
        self.assertEqual(preflight((90, 201), .45, args)["output"], (90, 201))
        args = parser().parse_args(["a", "-o", "b", "--presentation", "phone", "--bar-scale", "0"])
        self.assertEqual(preflight((160, 100), 2.66, args)["output"], (100, 266))

    def test_subject_room_respects_edges_and_locks(self):
        axis = np.arange(401)
        offsets = np.array([0, 50, 100])
        score = _subject_context(offsets, 200, 400, 100, 200, axis, axis)
        np.testing.assert_array_equal(score, [0, 1, 0])
        self.assertEqual(_subject_context(np.array([0]), 200, 400, 0, 160, axis, axis)[0], 1)
        image = Image.new("RGB", (420, 220), "gray")
        for box in ((0, 10, 140, 200), (65, 15, 226, 198), (242, 0, 420, 220)):
            l, t, r, b = choose(image, 1., [box])
            self.assertTrue(l <= box[0] and t <= box[1] and r >= box[2] and b >= box[3])


class SeamTest(unittest.TestCase):
    def test_step_threshold_in_both_directions(self):
        band = np.full((300, 16, 3), 110., float)
        for sign in (-1, 1):
            self.assertFalse(seam_metrics(band, band+sign*24)[-1])
            self.assertTrue(seam_metrics(band, band+sign*25)[-1])
        ramp = band + np.arange(16)[None, :, None]*2
        self.assertFalse(seam_metrics(ramp, ramp+32)[-1])
        self.assertTrue(seam_metrics(ramp, ramp-16)[-1])

    def test_diagonal_ridge_is_distinct_from_fixed_seam(self):
        y, x = np.mgrid[0:512, -16:16].astype(float)
        for slope in (0., .012, .018, .025, .03):
            with self.subTest(slope=slope):
                line = 72. + 152.*np.exp(-.5*((x-slope*(y-230))/.87)**2)
                a, b = np.split(np.repeat(line[..., None], 3, axis=2), 2, axis=1)
                self.assertEqual(bool(seam_metrics(a, b)[-1]), slope == 0.)

    def test_corrupt_strip_on_structured_light(self):
        rng = np.random.default_rng(229)
        background = rng.normal(116, 25, (600, 1, 3)) + rng.normal(0, 1.5, (600, 32, 3))
        y, x = np.mgrid[0:600, -16:16].astype(float)
        for slope in (0., .007, .015):
            with self.subTest(slope=slope):
                ridge = 66.*np.exp(-.5*((x+.5-slope*(y-250))/1.6)**2)
                a, b = np.split(background+ridge[..., None], 2, axis=1)
                self.assertFalse(seam_metrics(a, b)[-1])
                for colour in (0, 255):
                    changed = b.copy()
                    changed[218:367, :2] = colour
                    self.assertTrue(seam_metrics(a, changed)[-1])
                self.assertTrue(seam_metrics(a, np.clip(b+48, 0, 255))[-1])
                self.assertTrue(seam_metrics(a, np.roll(b, 5, axis=0))[-1])

    def test_texture_displacement_needs_consistent_evidence(self):
        rows = np.random.default_rng(95).normal(118, 26, (340, 1, 3))
        a = np.repeat(rows, 16, axis=1)
        for step in (0, 2, -2):
            self.assertIsNone(detail_displacement(a, np.roll(a, step, axis=0)))
        for step in (4, -4, 6, -6):
            b = np.roll(a, step, axis=0)
            self.assertEqual(detail_displacement(a, b)[0], step)
            self.assertTrue(seam_metrics(a, b)[-1])
        self.assertIsNone(detail_displacement(a[:239], b[:239]))
        self.assertIsNone(detail_displacement(a[:, :1], b))
        self.assertIsNone(detail_displacement(a, np.zeros_like(a)))


class HandoffTest(unittest.TestCase):
    def test_pixel_control_catches_reverse_rotation(self):
        from accept_delivery import check_orientation
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            control, right, wrong = [root/(k+".png") for k in ("control", "right", "wrong")]
            raw = Image.new("RGB", (53, 21), "black")
            raw.paste((0, 100, 90), (1, 2, 17, 11))
            raw.save(control)
            raw.transpose(Image.Transpose.ROTATE_270).save(right)
            raw.transpose(Image.Transpose.ROTATE_90).save(wrong)
            for fmt in ("xpan", "univisium"):
                self.assertTrue(check_orientation(right, control, fmt)["pixel_match"])
                with self.assertRaises(ValueError):
                    check_orientation(wrong, control, fmt)
            for fmt in ("portrait195", "portrait20"):
                self.assertTrue(check_orientation(right, right, fmt)["pixel_match"])
                with self.assertRaises(ValueError):
                    check_orientation(wrong, right, fmt)

    def test_installed_archive_rejects_mutation_and_traversal(self):
        from accept_delivery import check_archive
        import zipfile
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/"release.zip"
            prefix = "van-cinematic-gr-photo/"
            names = ("SKILL.md", "scripts/accept_delivery.py", "scripts/cinematic_frame.py",
                     "luts/manifest.json", "luts/rich/manifest.json")
            with zipfile.ZipFile(path, "x") as archive:
                for name in names:
                    (root/name).parent.mkdir(exist_ok=True, parents=True)
                    (root/name).write_bytes(b"installed")
                    archive.writestr(prefix+name, b"installed")
            self.assertEqual(check_archive(path, root), len(names))
            (root/"SKILL.md").write_bytes(b"stale")
            with self.assertRaisesRegex(ValueError, "differs"):
                check_archive(path, root)
            (root/"SKILL.md").write_bytes(b"installed")
            with zipfile.ZipFile(path, "a") as archive:
                archive.writestr(prefix+"../outside", b"unexpected")
            with self.assertRaisesRegex(ValueError, "invalid"):
                check_archive(path, root)


class LoaderTest(unittest.TestCase):
    def test_yunet_uses_buffer_with_unicode_paths(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import vision
        fake = SimpleNamespace(FaceDetectorYN=Mock(), COLOR_RGB2BGR=4,
                               cvtColor=lambda image, code: image)
        create = fake.FaceDetectorYN.create
        create.return_value.detect.return_value = (1, np.array([[3, 7, 20, 21]]))
        with TemporaryDirectory() as tmp, patch.dict("sys.modules", cv2=fake):
            folder = Path(tmp)/"人物 模型"
            folder.mkdir()
            (folder/vision.FILES["yunet"]).write_bytes(b"onnx fixture")
            fixture = [vision.FILES["yunet"], "", hashlib.sha256(b"onnx fixture").hexdigest()]
            with patch.dict(os.environ, VAN_MODEL_DIR=str(folder), TEMP=str(folder)), \
                 patch.dict(vision.MODELS, download=[fixture]):
                result = list(vision.infer(Image.new("RGB", (110, 82)), "yunet"))
        create.assert_called_once_with("onnx", b"onnx fixture", b"", (110, 82), .8)
        self.assertEqual(result, [(3, 7, 23, 28)])


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.live = self.root/"luts"
        # Tiny cubes keep corruption tests fast. Profiles and the number of
        # files come from the real baker. Full-size verification runs separately.
        small = patch.object(bake_luts, "N", 2)
        small.start()
        self.addCleanup(small.stop)
        for rich in (False, True):
            folder = self.live/"rich" if rich else self.live
            generation = ".generation-checked"
            snap = folder/generation
            snap.mkdir(parents=True)
            profiles = bake_luts.profiles_for(rich=rich)
            files = {}
            for name in profiles:
                header = f'TITLE "{Path(name).stem}"\nLUT_3D_SIZE 2\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n'
                blob = (header + '0.000000 0.000000 0.000000\n'*8).encode("ascii")
                files[name] = hashlib.sha256(blob).hexdigest()
                for target in (folder, snap):
                    (target/name).write_bytes(blob)
            manifest = dict(generation=generation, files=files, profiles=profiles,
                            domain="sRGB", size=2, spatial_only=bake_luts.SPATIAL_ONLY)
            for target in (folder, snap):
                (target/"manifest.json").write_bytes(json.dumps(manifest).encode("utf-8"))
        self.snapshot = self.live/".generation-checked"

    def test_distribution_uses_only_live_trees(self):
        self.assertEqual(len(list(active_snapshots(self.root))), 76)
        with contextlib.redirect_stdout(io.StringIO()):
            for folder in (self.live, self.live/"rich"):
                self.assertEqual(verify(folder, distribution=True), [])
            extra = self.live/".generation-past"
            extra.mkdir()
            self.assertEqual(verify(self.live), [extra])
            with self.assertRaisesRegex(ValueError, "distribution"):
                verify(self.live, distribution=True)
            self.assertTrue(extra.is_dir())

    def test_reject_missing_changed_and_unlisted_cubes(self):
        for folder in (self.live, self.snapshot):
            member = folder/"van-film_grit.cube"
            original = member.read_bytes()
            member.unlink()
            with self.assertRaises(ValueError):
                verify(self.live)
            member.write_bytes(original[:-2]+b"1\n")
            with self.assertRaises(ValueError):
                verify(self.live)
            member.write_bytes(original)
        (self.snapshot/"extra.cube").touch()
        with self.assertRaises(ValueError):
            verify(self.live)

    def test_manifest_integrity(self):
        path = self.live/"manifest.json"
        snap = self.snapshot/"manifest.json"
        raw = path.read_bytes()
        data = json.loads(raw)
        for v in (raw+b"\r\n", b"\xef\xbb\xbf"+raw, b'{"size": 2,'+raw[1:],
                  json.dumps(dict(data, generation="../elsewhere")).encode(),
                  json.dumps(dict(data, domain="p3")).encode(),
                  json.dumps(dict(data, profiles=bake_luts.profiles_for(rich=True))).encode()):
            path.write_bytes(v)
            snap.write_bytes(v)
            with self.assertRaises(ValueError):
                verify(self.live)
        path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "snapshot mismatch"):
            verify(self.live)

    def test_external_asset_identity(self):
        from types import SimpleNamespace
        exe = self.root/"bin"/"python"
        opts = SimpleNamespace(level="release", venv_python=exe)
        tool = self.root/"ssim tool"
        model = self.root/"detector.onnx"
        model.write_bytes(b"model data")
        tool.write_bytes(b"tool")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(seam_tool(exe), exe.parent/("ssimulacra2.exe" if os.name=="nt" else "ssimulacra2"))
            os.environ.update(VAN_SSIMULACRA2=str(tool), VAN_MODEL_DIR=str(self.root))
            self.assertEqual(seam_tool(exe), tool)
            self.assertEqual(set(external_assets(opts)), {model, tool})


if __name__ == "__main__":
    unittest.main()
