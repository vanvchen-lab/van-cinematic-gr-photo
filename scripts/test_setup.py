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


class PrivacyInstallerTests(unittest.TestCase):
    def test_offline_fetch_is_never_called_when_asset_missing(self):
        with TemporaryDirectory() as tmp, patch.object(setup, "OFFLINE", True), \
                patch.dict(os.environ, {"VAN_ASSET_CACHE": tmp}), \
                patch.object(setup, "fetch") as fetch:
            target = Path(tmp) / "destination" / "asset.bin"
            with self.assertRaisesRegex(SystemExit, "Offline asset missing"):
                setup.download("https://example.invalid/asset.bin", target, "irrelevant")
            self.assertFalse(target.exists())
            fetch.assert_not_called()

    def test_offline_pip_cannot_use_inherited_index_or_find_links(self):
        with TemporaryDirectory() as tmp, patch.object(setup, "OFFLINE", True), \
                patch.object(setup, "WHEELHOUSE", Path(tmp)), \
                patch.dict(os.environ, {"PIP_INDEX_URL": "https://example.invalid",
                                        "PIP_FIND_LINKS": "https://example.invalid/wheels"}), \
                patch.object(setup, "run") as run:
            cmd = setup.pip_install_cmd(Path("python"))
            self.assertIn("--no-index", cmd)
            self.assertIn("--only-binary=:all:", cmd)
            self.assertIn(str(Path(tmp)), cmd)
            setup.run_pip_install(cmd+["example==1"])
            env = run.call_args.kwargs["env"]
            self.assertNotIn("PIP_INDEX_URL", env)
            self.assertNotIn("PIP_FIND_LINKS", env)
            self.assertEqual(env["PIP_CONFIG_FILE"], os.devnull)

    def test_offline_hash_whitelist_rejects_bad_and_unrecognized_wheel(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            filename=next(iter(setup.MP_WHEEL_DIGESTS))
            good=folder/filename
            good.write_bytes(b"known")
            with patch.dict(setup.MP_WHEEL_DIGESTS, {filename:hashlib.sha256(b"known").hexdigest()}):
                setup.checked_media_wheels(folder)
                good.write_bytes(b"tampered")
                with self.assertRaisesRegex(SystemExit, "Unverified MediaPipe wheel"):
                    setup.checked_media_wheels(folder)
                good.write_bytes(b"known")
                (folder / "Mediapipe-1.5.0-py3-none-win_amd64.whl").write_bytes(b"wrong")
                with self.assertRaisesRegex(SystemExit, "Unverified MediaPipe wheel"):
                    setup.checked_media_wheels(folder)

    def test_existing_telemetry_sdk_is_not_silently_downgraded(self):
        with self.assertRaisesRegex(SystemExit, "Use a new --venv"):
            setup.check_media_version("numpy==1.26.4\nmediapipe==1.5.0\n")
        setup.check_media_version("mediapipe==0.10.21\n")
        setup.check_media_version("numpy==1.26.4\n")

    def test_direct_runtime_refuses_new_sdk_before_native_import(self):
        import detector_runtime
        detector_runtime.mediapipe.cache_clear()
        self.addCleanup(detector_runtime.mediapipe.cache_clear)
        with patch.object(detector_runtime.metadata, "version", return_value="1.5.0"), \
                patch.object(detector_runtime, "import_module") as native_import:
            with self.assertRaisesRegex(RuntimeError, "was not imported"):
                detector_runtime.mediapipe()
            native_import.assert_not_called()

    def test_supported_abi_is_explicit(self):
        for version, arch, os_name, libc, impl, expected in (
            ((3,12),"x86_64","Linux",("glibc","2.28"),"CPython",True),
            ((3,12),"x86_64","Linux",("glibc","2.27"),"CPython",False),
            ((3,12),"aarch64","Linux",("glibc","2.39"),"CPython",False),
            ((3,12),"AMD64","Windows",("",""),"CPython",True),
            ((3,12),"ARM64","Windows",("",""),"CPython",False),
            ((3,13),"AMD64","Windows",("",""),"CPython",False),
            ((3,12),"AMD64","Windows",("",""),"PyPy",False),
        ):
            self.assertEqual(setup.supported_full_platform(version, arch, os_name, libc, impl), expected)


class CoreRuntimeTests(unittest.TestCase):
    def test_required_capability_or_import_failure_is_not_success(self):
        import sys
        from contextlib import redirect_stdout, redirect_stderr
        from PIL import features
        import core_check
        native_check=features.check
        for module in ('numpy','PIL'):
            with patch.dict(sys.modules,{module:None}),redirect_stdout(io.StringIO()) as out,redirect_stderr(io.StringIO()) as err:
                self.assertEqual(core_check.main(),2)
                self.assertNotIn('Core runtime PASS',out.getvalue())
                self.assertIn('Core runtime FAIL',err.getvalue())
        for feature,reason in (('littlecms2','LittleCMS'),('freetype2','FreeType')):
            with patch.object(features,'check',side_effect=lambda name: False if name==feature else native_check(name)),redirect_stdout(io.StringIO()) as out,redirect_stderr(io.StringIO()) as err:
                self.assertEqual(core_check.main(),2)
                self.assertNotIn('Core runtime PASS',out.getvalue())
                self.assertIn(reason,err.getvalue())
        with patch('PIL.__version__','99.0.0'),redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()) as err:
            self.assertEqual(core_check.main(),2)
            self.assertIn('pillow=99.0.0',err.getvalue())

    def test_optional_heif_and_missing_models_do_not_fail_core(self):
        from contextlib import redirect_stdout, redirect_stderr
        import core_check, photo_input
        with patch.object(photo_input,'_codec',None),patch.object(photo_input,'_codec_error','ImportError'),redirect_stdout(io.StringIO()) as out,redirect_stderr(io.StringIO()):
            # Real pinned core libraries and actual PNG/JPEG/ICC conversion.
            self.assertEqual(core_check.main(),0)
        self.assertIn('HEIF/HEIC unavailable',out.getvalue())
        self.assertIn('PNG/JPEG ICC round-trip OK',out.getvalue())

    def test_core_install_and_inspect_route_to_required_check_only(self):
        from contextlib import redirect_stdout
        import sys, subprocess
        with TemporaryDirectory() as tmp:
            folder=Path(tmp);exe=setup.venv_python(folder);exe.parent.mkdir();exe.touch()
            for inspect in (False,True):
                for broken in (False,True):
                    argv=['setup','--core','--venv',str(folder)]+(['--inspect'] if inspect else [])
                    seen=[]
                    def run(command,*args,**kwargs):
                        seen.append(command)
                        if broken and any(str(x).endswith('core_check.py') for x in command):
                            raise subprocess.CalledProcessError(2,command)
                    with patch.object(sys,'argv',argv),patch.dict(os.environ,{},clear=True),patch.object(setup,'check_target'),patch.object(setup,'install_tier'),patch.object(setup,'verify_luts') as luts,patch.object(setup,'run',side_effect=run),patch.object(setup,'self_check',side_effect=AssertionError('full self-check called')),patch.object(setup,'require_full_runtime',side_effect=AssertionError('full dependencies checked')),patch.object(setup,'ensure_linux',side_effect=AssertionError('EGL checked')),patch.object(setup,'external_models',side_effect=AssertionError('models checked')),redirect_stdout(io.StringIO()) as out:
                        if broken:
                            with self.assertRaisesRegex(SystemExit,'Core runtime self-check failed'):
                                setup.main()
                            self.assertNotIn('Setup complete.',out.getvalue())
                            luts.assert_not_called()
                        else:
                            self.assertEqual(setup.main(),0)
                            self.assertEqual('Setup complete.' in out.getvalue(),not inspect)
                            luts.assert_called_once()
                    self.assertEqual(sum(any(str(x).endswith('core_check.py') for x in c) for c in seen),1)

    def test_core_target_does_not_probe_optional_native_dependencies(self):
        import json
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            metadata=json.dumps([[3,12],'x86_64',64,str(folder),'base','Linux',['glibc','2.39'],'CPython'])
            with patch.object(setup.subprocess,'check_output',side_effect=[metadata,'Pillow==10.2.0\nnumpy==1.26.4\n']),patch.object(setup,'linux_status',side_effect=AssertionError('optional libraries probed')),patch.object(setup,'check_media_version',side_effect=AssertionError('MediaPipe checked')):
                setup.check_target(folder,folder/'bin/python',core=True)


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

