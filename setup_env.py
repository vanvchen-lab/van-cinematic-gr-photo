#!/usr/bin/env python3
"""One-click reproducible setup for van-cinematic-gr-photo.

Creates .venv (Python 3.12), installs the pinned dependencies, downloads the
MediaPipe / YuNet models and (when no system CJK font exists) Noto Sans SC
into the venv (online setup), checks Linux runtime libraries for MediaPipe and OpenCV on
headless machines, then verifies everything with --self-check and a smoke
run (37-recipe preview, print400 frame, smart-crop with protection).

Usage:
    ./setup.sh                 # full photo features, models, fonts and acceptance libraries
    ./setup.sh --no-acceptance # full photo features, skip colour/OCIO/scikit-image suites
    ./setup.sh --core          # Pillow + NumPy only for grading/framing/LUT, no models or detectors
    ./setup.sh --offline --wheelhouse /path/to/wheels  # explicit verified local assets and packages
    python3 setup_env.py --help
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import platform
import shutil
import json
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import urllib.error
import http.client
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "scripts"))
import native_runtime
from detector_runtime import MP_VERSION

# Official old MediaPipe wheels for CPython 3.12. Do not modify their binaries.
MP_WHEEL_DIGESTS = {
    "mediapipe-0.10.21-cp312-cp312-manylinux_2_28_x86_64.whl": "956eb1ebc275c629e61b085b2cab89c3a5b9e93bad1bb107348d98dafb5a4bb5",
    "mediapipe-0.10.21-cp312-cp312-win_amd64.whl": "d07b5e69308411161286ea4e48be2ea3e9ab62745143fcb0cb4acced0517e341",
    "mediapipe-0.10.21-cp312-cp312-macosx_11_0_x86_64.whl": "96bf0dafa9851c74b1f930090193f23c257ccf4bb1bdebbd2ca3a02397011c0e",
    "mediapipe-0.10.21-cp312-cp312-macosx_11_0_universal2.whl": "a65508f8c0e28a73f519c8a717f95949b9d5b2fb3bf4a632b181cdb71224d62e",
}
OFFLINE = False
WHEELHOUSE = None


def checked_media_wheels(folder: Path) -> None:
    """Reject a missing, unexpected, or modified detector wheel before pip.

    All matching wheels present are checked; pip still chooses the compatible
    platform tag. No installation from an unverified MediaPipe artifact.
    """
    matches = sorted(w for w in folder.iterdir()
                     if w.is_file() and w.name.lower().startswith("mediapipe-")
                     and w.suffix.lower() == ".whl")
    if not matches:
        raise SystemExit("Offline wheelhouse lacks a verified MediaPipe 0.10.21 wheel")
    for wheel in matches:
        expected = MP_WHEEL_DIGESTS.get(wheel.name)
        if not expected or sha256(wheel) != expected:
            raise SystemExit(f"Unverified MediaPipe wheel in offline wheelhouse: {wheel.name}")
        print("  verified official MediaPipe wheel", wheel.name)


def pip_install_cmd(python):
    cmd = [str(python), "-m", "pip", "install", "--disable-pip-version-check",
           "--only-binary=:all:"]
    if OFFLINE:
        if WHEELHOUSE is None or not WHEELHOUSE.is_dir():
            raise SystemExit("Offline install requires a readable --wheelhouse directory")
        cmd.extend(["--no-index", "--find-links", str(WHEELHOUSE)])
    return cmd


def run_pip_install(cmd):
    """Offline pip gets no inherited indexes, links, constraints or config."""
    if OFFLINE:
        env = {key: value for key, value in os.environ.items()
               if not key.upper().startswith("PIP_")}
        env["PIP_CONFIG_FILE"] = os.devnull
        run(cmd, env=env)
    else:
        run(cmd)


def require_full_runtime(python):
    """Verify the actual dependency metadata before importing a native SDK."""
    required = {}
    for filename in ("requirements.txt", "requirements-full.txt"):
        for raw in (ROOT / filename).read_text(encoding="utf-8").splitlines():
            pin, _, marker = raw.partition("#")
            if marker.strip() == "optional-heif":
                continue
            if "==" in pin:
                key, version = pin.strip().split("==", 1)
                required[key] = version
    if required.get("mediapipe") != MP_VERSION:
        raise SystemExit("MediaPipe requirement and privacy-verified SDK version disagree")
    code = ("import importlib.metadata as m,json,sys; "
            "print(json.dumps({n:m.version(n) for n in sys.argv[1:]}))")
    try:
        actual = json.loads(subprocess.check_output(
            [str(python), "-IB", "-c", code, *required], text=True))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        raise SystemExit("Full dependency metadata is incomplete; use a fresh verified venv") from exc
    mismatch = [f"{n}={actual.get(n)!r} (requires {v})"
                for n, v in required.items() if actual.get(n) != v]
    if mismatch:
        raise SystemExit("Full runtime version mismatch: " + ", ".join(mismatch)
                         + ". Use a fresh verified venv; no silent fallback.")
    print("Full runtime dependency pins verified")


def supported_full_platform(version, arch, os_name, libc, implementation):
    """Scope supported official MediaPipe wheel IDs to CPython 3.12."""
    if tuple(version) != (3, 12) or implementation != "CPython":
        return False
    arch = arch.lower()
    if os_name == "Linux":
        try:
            abi = tuple(map(int, libc[1].split(".")[:2]))
        except (ValueError, AttributeError, IndexError):
            return False
        return arch == "x86_64" and libc[0] == "glibc" and abi >= (2, 28)
    if os_name == "Windows":
        return arch in ("amd64", "x86_64")
    if os_name == "Darwin":
        return arch in ("arm64", "x86_64")
    return False


# (filename in <venv>/models, official source URL, sha256)
MODEL_CONFIG = json.loads((ROOT / "config/models.json").read_text(encoding="utf-8"))
MODELS = MODEL_CONFIG["download"]

# The bundled detector is checked against the same digest during inference.
_model_name, _model_sha = MODEL_CONFIG["bundled_yolox"]
YOLOX = (ROOT / "models" / _model_name, _model_sha)

# (filename in <venv>/fonts, source URL, sha256) - SIL OFL 1.1
FONT_FILES = [
    (
        "NotoSansSC.ttf",
        "https://github.com/google/fonts/raw/main/ofl/notosanssc/"
        "NotoSansSC%5Bwght%5D.ttf",
        "a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da",
    ),
    (
        "OFL.txt",
        "https://github.com/google/fonts/raw/main/ofl/notosanssc/OFL.txt",
        "1c05c68c34f9708415aada51f17e1b0092d2cea709bf4a94cd38114f9e73d7d9",
    ),
]

SYSTEM_FONTS = [
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "C:/Windows/Fonts/msyh.ttc",
]

def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(url: str, part: Path, name: str) -> None:
    """Retry a transient transport failure once, never a hash mismatch."""
    if OFFLINE:
        raise SystemExit(f"Offline setup refuses to download {name}; supply it in VAN_ASSET_CACHE.")
    request = urllib.request.Request(url, headers={"User-Agent": "van-cinematic-gr-photo setup"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=90) as response, part.open("wb") as out:
                shutil.copyfileobj(response, out, 1 << 20)
                length = response.headers.get("Content-Length")
                if length and length.isdecimal() and out.tell() != int(length):
                    raise http.client.IncompleteRead(b"")
            return
        except (urllib.error.URLError, ConnectionError, TimeoutError,
                http.client.IncompleteRead) as exc:
            status = getattr(exc, "code", 0)
            if attempt or (status and status not in (408, 429, 500, 502, 503, 504)):
                raise SystemExit(f"Download failed for {name}: {exc}. Supply a verified "
                                 f"copy named {name} in VAN_ASSET_CACHE and rerun setup.") from exc
            print("  transient network error, retrying", name)
            time.sleep(1)


def download(url: str, dest: Path, expected: str) -> None:
    if dest.is_file() and sha256(dest) == expected:
        print(f"  ok (cached, sha256 verified) {dest.name}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    cache = os.environ.get("VAN_ASSET_CACHE")
    local = Path(cache) / dest.name if cache else None
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        part = Path(folder) / "download"
        if local is not None and local.is_file():
            print("  local asset", local)
            shutil.copyfile(local, part)
        else:
            if OFFLINE:
                raise SystemExit(f"Offline asset missing: {dest.name}. "
                                 "Supply the verified file in VAN_ASSET_CACHE.")
            print(f"  downloading {dest.name} <- {url}")
            fetch(url, part, dest.name)
        actual = sha256(part)
        if actual != expected:
            raise SystemExit(
                f"sha256 mismatch for {dest.name}: got {actual}, expected {expected}. "
                "Refusing to install an unverified file. "
                + (f"Check VAN_ASSET_CACHE file {local}." if local and local.is_file() else
                   "Check the download or supply a verified copy in VAN_ASSET_CACHE.")
            )
        part.replace(dest)
    print(f"  ok (sha256 verified) {dest.name}")


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    print("+", " ".join(str(c) for c in cmd))
    return subprocess.run(cmd, check=True, **kwargs)


def venv_python(venv: Path) -> Path:
    if os.name == "nt":
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def install_libraries(package: Path, names, target: Path) -> None:
    """Copy only requested ELF libraries. Never run package maintainer scripts."""
    tool = shutil.which("dpkg-deb")
    if not tool:
        raise OSError("install dpkg-deb or provide the system libraries")
    archive = subprocess.run([tool, "--fsys-tarfile", str(package)],
                             check=True, stdout=subprocess.PIPE).stdout
    prefix = "usr/lib/x86_64-linux-gnu/"
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tar:
        members = {m.name.removeprefix("./"): m for m in tar}
        for name in names:
            if Path(name).name != name or not name.startswith("lib"):
                raise ValueError("invalid library name")
            key = prefix + name
            member = members[key]
            if member.issym():
                # Read the named regular file from the archive. Never create
                # symlinks in a user's environment or extract arbitrary paths.
                if Path(member.linkname).name != member.linkname:
                    raise ValueError("unexpected library link")
                member = members[prefix + member.linkname]
            if not member.isfile() or not 0 < member.size < (32 << 20):
                raise ValueError("invalid library member " + name)
            with tar.extractfile(member) as stream:
                payload = stream.read()
            if not payload.startswith(b"\x7fELF"):
                raise ValueError("not an ELF library " + name)
            with tempfile.NamedTemporaryFile(dir=target, delete=False) as out:
                candidate = Path(out.name)
                out.write(payload)
            try:
                candidate.chmod(0o644)
                candidate.replace(target / name)
            finally:
                candidate.unlink(missing_ok=True)


def linux_status(venv: Path):
    missing = []
    for name in native_runtime.CV + native_runtime.EGL:
        try:
            native_runtime.require((name,), venv)
        except OSError as exc:
            missing.append(name)
            print("  missing", name, exc)
    return missing


def supports_local_runtime():
    """Only the packaged x86-64 ELF ABI is eligible for missing library repair."""
    libc, version = platform.libc_ver()
    try:
        major, minor = map(int, version.split(".")[:2])
    except (ValueError, AttributeError):
        return False
    return (platform.machine() in ("x86_64", "AMD64") and libc == "glibc"
            and (major, minor) >= (2, 38) and not os.environ.get("VAN_NATIVE_DIR"))


def ensure_linux(venv: Path) -> None:
    if sys.platform != "linux":
        return
    missing = linux_status(venv)
    if not missing:
        print("  ok OpenCV GL/GLib and EGL/GLES loadable")
        return
    advice = ("Install system packages libgl1 libglib2.0-0 libegl1 libgles2 "
              "(Ubuntu 24.04: libglib2.0-0t64), then rerun setup.")
    if not supports_local_runtime():
        raise SystemExit("Missing Linux dependencies: " + ", ".join(missing) + ". " + advice)
    target = native_runtime.directory(venv)
    if not target.resolve().is_relative_to(venv.resolve()):
        raise SystemExit("Refusing a native library path outside the venv")
    print("  Installing missing Linux libraries inside", target)
    # OpenCV's regular contrib wheel is required by this MediaPipe release.
    # Do not install two different wheels into the same cv2 namespace.
    with tempfile.TemporaryDirectory() as tmp:
        for names, path, expected in native_runtime.PACKAGES:
            # GLib on its own needs neither X11 nor GL dispatch. When
            # only EGL or GLES is absent, keep the X11 stack untouched.
            if "libGL.so.1" not in missing:
                needed = set(missing)
                if needed.intersection(native_runtime.EGL):
                    needed.add("libGLdispatch.so.0")
                if needed.isdisjoint(names):
                    continue
            required = []
            for name in names:
                try:
                    native_runtime.load(name, target)
                except OSError:
                    required.append(name)
            if not required:
                continue
            deb = Path(tmp) / Path(path).name
            try:
                download("https://archive.ubuntu.com/ubuntu/" + path, deb, expected)
                install_libraries(deb, required, target)
                for name in required:
                    native_runtime.load(name, target)
            except (OSError, ValueError, KeyError, subprocess.CalledProcessError,
                    tarfile.TarError) as exc:
                raise SystemExit(f"Failed to install {required}: {exc}. {advice}") from exc
    native_runtime.preload.cache_clear()
    if linux_status(venv):
        raise SystemExit("Linux native library check failed. " + advice)
    print("  ok OpenCV GL/GLib and EGL/GLES loadable (venv)")



def ensure_font(venv: Path, mode: str) -> bool:
    """Return True when a font was downloaded into the venv."""
    if os.environ.get("VAN_CJK_FONT"):
        # An explicit font search list replaces the default list at runtime.
        print("  Using VAN_CJK_FONT. Preview glyph coverage is checked below.")
        return False
    if mode == "never":
        return False
    if mode == "auto" and any(Path(p).is_file() for p in SYSTEM_FONTS):
        print("  ok system CJK font found, skipping font download")
        return False
    for name, url, expected in FONT_FILES:
        download(url, venv / "fonts" / name, expected)
    return True


def require_core_runtime(python: Path) -> None:
    """Fail closed on required core features without invoking model inference."""
    print("Core self-check (no detector models or SDK inference)")
    try:
        run([str(python), "-IB", str(ROOT / "scripts" / "core_check.py")])
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit("Core runtime self-check failed; required Pillow/NumPy, CMS or FreeType "
                         "capability is unavailable. Setup incomplete.") from exc


def self_check(python: Path) -> str:
    result = subprocess.run(
        [str(python), str(ROOT / "scripts" / "cinematic_frame.py"), "--self-check"],
        capture_output=True,
        text=True,
    )
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    if result.returncode != 0:
        raise SystemExit("self-check failed to run")
    return result.stdout


def smoke(python: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        make = (
            "from PIL import Image, ImageDraw\n"
            "im = Image.new('RGB', (960, 640))\n"
            "d = ImageDraw.Draw(im)\n"
            "for y in range(640):\n"
            "    d.line([(0, y), (960, y)], fill=(30 + y // 4, 60, 140 - y // 8))\n"
            "d.ellipse([380, 180, 580, 380], fill=(240, 180, 90))\n"
            f"im.save({str(folder / 'input.jpg')!r})\n"
        )
        run([str(python), "-c", make])
        script = str(ROOT / "scripts" / "cinematic_frame.py")
        src = str(folder / "input.jpg")
        run([str(python), script, src, "--mode", "preview", "--width", "480",
             "-o", str(folder / "preview.png")])
        run([str(python), script, src, "--format", "xpan", "--recipe", "print400",
             "-o", str(folder / "frame.jpg")])
        run([str(python), script, src, "--format", "portrait195", "--recipe", "auto",
             "--smart-crop", "--require-protection", "-o", str(folder / "smart.jpg")])
        for name in ("preview.png", "frame.jpg", "smart.jpg"):
            out = folder / name
            if not out.is_file() or out.stat().st_size == 0:
                raise SystemExit(f"smoke test produced no {name}")
            print(f"  ok smoke {name} ({out.stat().st_size} bytes)")


def verify_luts(python: Path, rebuild: bool = False) -> None:
    # Check shipped bytes in both normal and rich trees. No installation
    # path may silently rebake or overwrite an existing generation. The
    # install path may rebuild a snapshot that git distribution could not
    # carry, only from flat files verified against the manifest SHA-256.
    print("LUT inventory, manifest and active snapshot checks")
    cmd = [str(python), "-B", str(ROOT / "scripts" / "verify_luts.py")]
    if rebuild:
        cmd.append("--rebuild-missing")
    run(cmd)


def install_tier(python, requirements):
    """Install the required tier first. Missing HEIF wheels cannot disable JPEG.

    Keep the public -r files usable with pip, but isolate the single optional
    binary wheel in the one-click installer (also when resuming an existing venv).
    """
    names = ("requirements.txt","requirements-full.txt","requirements-acceptance.txt")
    cmd = pip_install_cmd(python)
    if OFFLINE and requirements.name != "requirements.txt":
        checked_media_wheels(WHEELHOUSE)
    with tempfile.TemporaryDirectory(prefix="van-photo-requirements-") as folder:
        dest = Path(folder)
        optional = []
        for name in names:
            keep = []
            for line in (ROOT/name).read_text(encoding="utf-8").splitlines():
                pin, _, marker = line.partition("#")
                if marker.strip()=="optional-heif":
                    if name!=names[0] or not pin.strip().startswith("pillow-heif=="):
                        raise ValueError("invalid optional HEIF requirement")
                    optional.append(pin.strip())
                else:
                    keep.append(line)
            (dest/name).write_text("\n".join(keep)+"\n",encoding="utf-8")
        if len(optional)!=1 or requirements.name not in names:
            raise ValueError("missing or ambiguous HEIF requirement")
        run_pip_install(cmd+["-r",str(dest/requirements.name)])
    try:
        run_pip_install(cmd+[optional[0]])
        run([str(python),"-IB","-c",
             "import pillow_heif; pillow_heif.register_heif_opener(); print('HEIF/HEIC decoder ready:',pillow_heif.__version__)"])
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"WARNING: HEIF/HEIC unavailable ({exc}); JPEG/PNG remain usable. "
              f"To enable HEIF, install {optional[0]} in this venv and rerun setup.", file=sys.stderr)


def check_opencv(packages):
    """Refuse to overwrite an unrelated wheel in the shared cv2 directory."""
    others = {"opencv-python", "opencv-python-headless", "opencv-contrib-python-headless"}
    found = {s.split("==", 1)[0].strip().lower().replace("_", "-")
             for s in packages.splitlines()}
    conflict = sorted(others.intersection(found))
    if conflict:
        raise SystemExit("Conflicting cv2 wheel(s): " + ", ".join(conflict)
                         + ". Use --venv with a new folder for opencv-contrib-python. "
                           "The existing environment was not changed.")


def check_media_version(packages):
    versions = {}
    for line in packages.splitlines():
        name, eq, version = line.partition("==")
        if eq:
            versions[name.strip().lower().replace("_", "-")] = version.strip()
    installed = versions.get("mediapipe")
    if installed and installed != MP_VERSION:
        raise SystemExit(f"Target already contains MediaPipe {installed}; "
                         f"privacy-pinned official version is {MP_VERSION}. "
                         "Use a new --venv. The existing environment was not changed.")


def external_models(venv, depth, matting):
    """An explicit runtime path is read-only. No blind downloads to a second tree."""
    folder = Path(os.environ.get("VAN_MODEL_DIR") or venv / "models")
    if folder.resolve() == (venv / "models").resolve():
        return False
    import depth_config, matte_config
    files = [(name, digest) for name, _, digest in MODELS if not name.endswith(".LICENSE")]
    for config, required in ((depth_config, depth), (matte_config, matting)):
        if required:
            files.append((config.MODEL, config.SHA))
    for name, expected in files:
        path = folder / name
        if not path.is_file() or sha256(path) != expected:
            raise SystemExit(f"Missing or invalid VAN_MODEL_DIR file: {path}. "
                             "Unset VAN_MODEL_DIR to install into the venv, or supply "
                             "verified files through VAN_ASSET_CACHE instead.")
    print("  verified external runtime models (read-only)", folder)
    return True


def check_target(venv, python, allow_python=False, *, core=False):
    """Inspect the actual target before pip, including an existing venv."""
    probe = ("import json,platform,struct,sys; print(json.dumps([list(sys.version_info[:2]),"
             "platform.machine(),8*struct.calcsize('P'),sys.prefix,sys.base_prefix,"
             "platform.system(),platform.libc_ver(),platform.python_implementation()]))")
    version,arch,bits,prefix,base,os_name,libc,implementation=json.loads(subprocess.check_output(
        [str(python),"-IB","-c",probe],text=True))
    print("Target",prefix,"Python",version,arch,bits)
    if Path(prefix).resolve()!=venv.resolve() or prefix==base:
        raise SystemExit("target must be an isolated venv at the requested location")
    if version!=[3,12] and not allow_python:
        raise SystemExit("target venv requires Python 3.12")
    if bits!=64:
        raise SystemExit("64-bit Python is required for the supported model environment")
    if not core and not supported_full_platform(version, arch, os_name, libc, implementation):
        raise SystemExit("Full privacy-pinned runtime needs CPython 3.12 on Linux x86_64 "
                         "glibc>=2.28, Windows x64, or macOS x86_64/arm64. "
                         "--allow-python may be used for untested core only; "
                         "no incompatible MediaPipe wheel substitution.")
    print("Free MiB",shutil.disk_usage(venv).free//2**20)
    packages = subprocess.check_output(
        [str(python),"-B","-m","pip","list","--disable-pip-version-check","--format=freeze"], text=True)
    print("Target packages", packages)
    if core:
        # Core has no detector, CJK model font or EGL dependency.
        return
    check_opencv(packages)
    check_media_version(packages)
    model_dir = Path(os.environ.get("VAN_MODEL_DIR") or venv/"models")
    print("Effective model directory", model_dir)
    if model_dir.resolve() != (venv/"models").resolve():
        print("VAN_MODEL_DIR overrides runtime inference. External models remain read-only.")
    print("Font override", os.environ.get("VAN_CJK_FONT") or "(none)")
    print("System or venv font candidate", any(Path(p).is_file() for p in SYSTEM_FONTS)
          or any((venv/"fonts"/f).is_file() for f in ("NotoSansSC.ttf", "NotoSansCJK-Regular.ttc")))
    if sys.platform=="linux":
        print("Missing native runtime", linux_status(venv))
    for name,_,digest in MODELS:
        path=model_dir/name
        if path.is_file():
            print(name,"verified" if sha256(path)==digest else "needs replacement")


def main() -> int:
    global OFFLINE, WHEELHOUSE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect",action="store_true",help="read-only existing target inspection")
    parser.add_argument("--venv", type=Path, default=ROOT / ".venv",
                        help="venv directory (default: ./.venv)")
    parser.add_argument("--matting", action="store_true", help="install the optional secondary MODNet portrait matte")
    parser.add_argument("--depth",action="store_true",help="also install optional MiDaS small for --depth-map auto")
    parser.add_argument("--core", action="store_true",
                        help="install the grading core and optional HEIF codec; skip models, font, EGL and acceptance")
    parser.add_argument("--no-acceptance", action="store_true",
                        help="install the full photo runtime and detector models, skipping colour-science/OpenColorIO/scikit-image suites")
    parser.add_argument("--font", choices=("auto", "always", "never"), default="auto",
                        help="CJK font for preview labels (default: auto)")
    parser.add_argument("--skip-smoke", action="store_true",
                        help="skip the preview/frame/smart-crop smoke run")
    parser.add_argument("--allow-python", action="store_true",
                        help="allow a Python other than 3.12 for untested core installations only")
    parser.add_argument("--offline", action="store_true",
                        help="setup uses only verified cached assets and an offline wheelhouse; "
                             "external native network isolation is still required for a strict privacy audit")
    parser.add_argument("--wheelhouse", type=Path, default=None,
                        help="directory of predownloaded official wheels (or VAN_WHEELHOUSE)")
    args = parser.parse_args()
    OFFLINE = args.offline
    wheelhouse = args.wheelhouse or os.environ.get("VAN_WHEELHOUSE")
    WHEELHOUSE = Path(wheelhouse).expanduser().resolve() if wheelhouse else None
    if OFFLINE and not args.inspect and (WHEELHOUSE is None or not WHEELHOUSE.is_dir()):
        parser.error("--offline requires --wheelhouse or VAN_WHEELHOUSE")
    if OFFLINE and args.inspect and args.wheelhouse:
        print("Offline inspection does not install wheels")
    if OFFLINE:
        print("Offline setup: no pip index or asset downloads. "
              "Run native inference in an OS-level no-egress environment for privacy verification.")
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ.pop("PYTHONPATH", None)
    if not os.environ.get("VAN_MODEL_DIR"):
        os.environ.pop("VAN_MODEL_DIR", None)

    if args.matting and args.core:
        parser.error("--matting requires full installation")
    if args.depth and args.core:
        parser.error("--depth requires full installation")
    if sys.version_info[:2] != (3, 12) and not args.allow_python:
        raise SystemExit(
            f"Python 3.12 required (pinned wheels are tested on 3.12.3); "
            f"this is {platform.python_version()}. Install Python 3.12 and "
            "re-run, e.g. PYTHON=python3.12 ./setup.sh, or pass --allow-python."
        )

    venv = args.venv.expanduser()
    if not venv.is_absolute():
        venv = (Path.cwd() / venv).resolve()
    python = venv_python(venv)
    if args.inspect:
        sys.dont_write_bytecode = True
        if not python.is_file():
            parser.error("no interpreter in target")
        check_target(venv,python,args.allow_python,core=args.core)
        run([str(python),"-B","-m","pip","check"])
        if args.core:
            require_core_runtime(python)
        else:
            require_full_runtime(python)
        verify_luts(python)
        if not args.core:
            sys.path.insert(0,str(ROOT/"scripts"))
            import depth_config, matte_config
            for config,required in ((depth_config,args.depth),(matte_config,args.matting)):
                asset=Path(os.environ.get("VAN_MODEL_DIR", venv/"models"))/config.MODEL
                valid=asset.is_file() and sha256(asset)==config.SHA
                print(config.MODEL,"verified" if valid else "missing or invalid")
                if required and not valid:
                    raise SystemExit("missing or corrupt requested model "+config.MODEL)
            run([str(python),"-B",str(ROOT/"scripts"/"cinematic_frame.py"),"--self-check","--strict",
                 *(["--full-models"] if args.depth and args.matting else [])])
        return 0
    if not python.is_file():
        print(f"Creating venv at {venv}")
        try:
            run([sys.executable, "-m", "venv", str(venv)])
        except subprocess.CalledProcessError:
            raise SystemExit(
                "venv creation failed. On Debian/Ubuntu install the venv "
                "package first: sudo apt install python3.12-venv"
            )
    else:
        print(f"Reusing venv at {venv}")

    check_target(venv,python,args.allow_python,core=args.core)
    external = not args.core and external_models(venv, args.depth, args.matting)
    if args.core:
        requirements = ROOT / "requirements.txt"
    elif args.no_acceptance:
        requirements = ROOT / "requirements-full.txt"
    else:
        requirements = ROOT / "requirements-acceptance.txt"
    print(f"Installing pinned dependencies from {requirements.name}")
    install_tier(python, requirements)
    if args.core:
        require_core_runtime(python)

    verify_luts(python, rebuild=True)
    font_downloaded = False
    if not args.core:
        if not external:
            print("Models ->", venv / "models")
            for name, url, expected in MODELS:
                download(url, venv / "models" / name, expected)
        if args.depth and not external:
            sys.path.insert(0,str(ROOT/"scripts"))
            from depth_config import MODEL, SHA
            download("https://github.com/isl-org/MiDaS/releases/download/v2_1/model-small.onnx",
                     venv/"models"/MODEL,SHA)
        if args.matting:
            run_pip_install(pip_install_cmd(python)+["onnxruntime==1.22.1"])
            if not external:
                import matte_config
                download("https://huggingface.co/Xenova/modnet/resolve/fa2fa546052fba4c08921230a26cc69a333fca12/onnx/model.onnx",
                         venv/"models"/matte_config.MODEL,matte_config.SHA)
        yolox, yolox_sha = YOLOX
        if not yolox.is_file() or sha256(yolox) != yolox_sha:
            raise SystemExit(f"repo model missing or corrupted: {yolox}")
        print(f"  ok (sha256 verified) {yolox.name} (in repo models/)")
        print("CJK font for preview labels")
        font_downloaded = ensure_font(venv, args.font)
        print("Linux libraries for OpenCV and MediaPipe")
        ensure_linux(venv)

    run([str(python),"-m","pip","check"])
    if not args.core:
        require_full_runtime(python)
        print("Self-check")
        report = self_check(python)
    else:
        report = ""  # The dedicated core capability probe already passed.
    if not args.core and "CJK False" in report and os.environ.get("VAN_CJK_FONT"):
        raise SystemExit("VAN_CJK_FONT lacks the preview glyphs. Supply a valid Chinese font or unset it.")
    if not args.core and "CJK False" in report and not font_downloaded and args.font != "never":
        print("System font lacks the preview glyphs; downloading Noto Sans SC")
        ensure_font(venv, "always")
        report = self_check(python)

    if not args.core:
        required = ["yolox inference OK","segmentation inference OK","CMS True", "CJK True", "cv2 4.11.0", f"mediapipe {MP_VERSION}"]
        if sys.platform == "linux":
            required.append("EGL/GLES OK")
        required.extend("probe_"+name+" inference OK" for name in ("face","yunet","hand"))
        if args.depth:
            required.append("midas inference OK")
        if args.matting:
            required.append("modnet inference OK")
        missing = [item for item in required if item not in report]
        model_lines = [line for line in report.splitlines()
                       if line.split(" ")[0] in ("face", "hand", "yunet")]
        if len(model_lines) != 3 or not all(line.endswith("True") for line in model_lines):
            missing.append("face/hand/yunet models")
        if missing:
            raise SystemExit(f"setup incomplete, self-check missing: {', '.join(missing)}")

        run([str(python), "-B", str(ROOT / "scripts" / "cinematic_frame.py"),
             "--self-check", "--strict", *(["--full-models"] if args.matting and args.depth else [])])

    if not args.skip_smoke and not args.core:
        print("Smoke run (37-recipe preview + print400 frame + smart-crop)")
        smoke(python)

    print("\nSetup complete.")
    print(f'  PY="{python}"')
    if args.core:
        print('  Core only. Use manual framing, inspect the subject before cropping.')
        print('  "$PY" scripts/cinematic_frame.py input.jpg --classic --rich --format xpan --recipe positive -o out.jpg')
    else:
        print('  "$PY" scripts/cinematic_frame.py input.jpg --mode preview -o preview.png')
        print('  "$PY" scripts/cinematic_frame.py input.jpg --format xpan --recipe auto -o out.jpg')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
