"""Offline tests for installation paths, pinned assets and Linux dependencies."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")

import hashlib
import importlib.util
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

spec = importlib.util.spec_from_file_location("van_setup", Path(__file__).resolve().parents[1] / "setup_env.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class AssetTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.model = self.base / "资料 [test]" / "a.bin"
        self.cache = self.base / "cache"
        self.cache.mkdir()
        self.data = b"verified fixture"
        self.digest = hashlib.sha256(self.data).hexdigest()
        self.url = "https://example.invalid/a.bin"
        override = patch.dict(os.environ, {"VAN_ASSET_CACHE": str(self.cache)})
        override.start()
        self.addCleanup(override.stop)

    def test_corrupt_cache_rejected_without_mutating_existing_asset(self):
        self.model.parent.mkdir()
        self.model.write_bytes(b"old")
        asset = self.cache / self.model.name
        asset.write_bytes(b"invalid")
        with patch("urllib.request.urlopen", side_effect=AssertionError):
            with self.assertRaisesRegex(SystemExit, "VAN_ASSET_CACHE"):
                setup.download(self.url, self.model, self.digest)
            self.assertEqual(self.model.read_bytes(), b"old")
            self.assertEqual(list(self.model.parent.iterdir()), [self.model])
            asset.write_bytes(self.data)
            setup.download(self.url, self.model, self.digest)
            self.assertEqual(self.model.read_bytes(), self.data)
            asset.unlink()
            setup.download(self.url, self.model, self.digest)

    def test_truncated_transfer_restarts_and_checks_digest(self):
        def reply(data):
            f = io.BytesIO(data)
            f.headers = {"Content-Length": str(len(self.data))}
            return f
        for failed in (reply(self.data[:2]), URLError("temporary")):
            with patch("urllib.request.urlopen", side_effect=[failed, reply(self.data)]) as fetch, \
                    patch("time.sleep") as sleep:
                setup.download(self.url, self.model, self.digest)
                self.assertEqual(fetch.call_count, 2)
                sleep.assert_called_once()
                self.assertEqual(self.model.read_bytes(), self.data)
                self.model.unlink()

    def test_permanent_network_error_and_bad_hash_are_not_retried(self):
        error = HTTPError(self.url, 404, "not found", {}, None)
        with patch("urllib.request.urlopen", side_effect=error) as fetch:
            with self.assertRaisesRegex(SystemExit, "VAN_ASSET_CACHE"):
                setup.download(self.url, self.model, self.digest)
            self.assertEqual(fetch.call_count, 1)
        response = io.BytesIO(b"damaged")
        response.headers = {}
        with patch("urllib.request.urlopen", return_value=response) as fetch:
            with self.assertRaisesRegex(SystemExit, "sha256"):
                setup.download(self.url, self.model, self.digest)
            self.assertEqual(fetch.call_count, 1)
        self.assertFalse(self.model.exists())

    def test_bundled_model_is_checked_before_native_load(self):
        import matching
        import photo_config
        self.model.parent.mkdir()
        data = b"sample network input"
        self.model.write_bytes(data)
        expected = hashlib.sha256(data).hexdigest()
        loaded = []
        matching._checked_detector(self.model, expected, loaded.append)
        self.model.write_bytes(b"new")
        with self.assertRaisesRegex(RuntimeError, "digest mismatch"):
            matching._checked_detector(self.model, expected, loaded.append)
        self.assertEqual(loaded, [data])
        path, digest = setup.YOLOX
        self.assertEqual([path.name, digest], photo_config.MODELS["bundled_yolox"])
        self.assertEqual(setup.sha256(path), digest)

    def test_model_override_is_checked_without_writing(self):
        with patch.dict(os.environ, {"VAN_MODEL_DIR": str(self.cache)}), \
                patch.object(setup, "MODELS", [(self.model.name, self.url, self.digest)]):
            with self.assertRaisesRegex(SystemExit, "VAN_MODEL_DIR"):
                setup.external_models(self.base, False, False)
            self.assertEqual(list(self.cache.iterdir()), [])
            (self.cache / self.model.name).write_bytes(self.data)
            self.assertTrue(setup.external_models(self.base, False, False))
            with self.assertRaises(SystemExit):
                setup.external_models(self.base, True, True)
            self.assertFalse((self.base / "models").exists())

    def test_no_duplicate_cv2_providers(self):
        setup.check_opencv("opencv-contrib-python==4.11.0.86\nnumpy==1.26.4\n")
        for name in ("opencv-python", "opencv-python-headless", "opencv_contrib_python_headless"):
            with self.assertRaisesRegex(SystemExit, "--venv"):
                setup.check_opencv(name+"==4.11.0.86")

    def test_explicit_font_list_takes_precedence(self):
        with patch.dict(os.environ, {"VAN_CJK_FONT": str(self.base / "font.ttf")}), \
                patch.object(setup, "download", side_effect=AssertionError):
            self.assertFalse(setup.ensure_font(self.base, "auto"))


class LinuxTests(unittest.TestCase):
    def test_supported_abi_and_read_only_override(self):
        for arch, libc, version, expected in (
            ("x86_64", "glibc", "2.39", True), ("x86_64", "glibc", "2.38", True),
            ("x86_64", "glibc", "2.37", False), ("aarch64", "glibc", "2.40", False),
            ("x86_64", "musl", "1.2", False), ("x86_64", "glibc", "unknown", False)):
            with patch("platform.machine", return_value=arch), \
                    patch("platform.libc_ver", return_value=(libc, version)), \
                    patch.dict(os.environ, {"VAN_NATIVE_DIR": ""}):
                self.assertEqual(setup.supports_local_runtime(), expected)
                os.environ["VAN_NATIVE_DIR"] = "/external"
                self.assertFalse(setup.supports_local_runtime())

    def test_missing_glib_does_not_request_x11_or_egl(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            missing = ["libglib-2.0.so.0", "libgthread-2.0.so.0"]
            available = set()
            def load(name, target):
                if name not in available:
                    raise OSError(name)
            def install(deb, names, where):
                self.assertTrue(where.is_relative_to(folder))
                self.assertEqual(set(names), set(missing))
                available.update(names)
            with patch.object(setup.sys, "platform", "linux"), \
                    patch.dict(os.environ, {"VAN_NATIVE_DIR": ""}), \
                    patch.object(setup, "supports_local_runtime", return_value=True), \
                    patch.object(setup, "linux_status", side_effect=[missing, []]), \
                    patch.object(setup.native_runtime, "load", side_effect=load), \
                    patch.object(setup, "download") as fetch, \
                    patch.object(setup, "install_libraries", side_effect=install):
                setup.ensure_linux(folder)
                self.assertEqual(fetch.call_count, 1)
                self.assertIn("libglib", fetch.call_args.args[0])

    def test_directory_escape_and_unsupported_hosts_stop_before_install(self):
        with TemporaryDirectory() as tmp, \
                patch.object(setup.sys, "platform", "linux"), \
                patch.object(setup, "linux_status", return_value=["libGL.so.1"]), \
                patch.object(setup.native_runtime, "directory", return_value=Path(tmp).parent), \
                patch.object(setup, "download", side_effect=AssertionError):
            with patch.object(setup, "supports_local_runtime", return_value=True):
                with self.assertRaisesRegex(SystemExit, "outside"):
                    setup.ensure_linux(Path(tmp))
            with patch.object(setup, "supports_local_runtime", return_value=False):
                with self.assertRaisesRegex(SystemExit, "libGL.so.1"):
                    setup.ensure_linux(Path(tmp))


if __name__ == "__main__":
    unittest.main()

