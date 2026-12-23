#!/usr/bin/env python3
"""One-click reproducible setup for van-cinematic-gr-photo.

Creates .venv (Python 3.12), installs the pinned dependencies, downloads the
MediaPipe / YuNet models and (when no system CJK font exists) Noto Sans SC
into the venv, restores the Linux EGL/GLES libraries MediaPipe needs on
headless machines, then verifies everything with --self-check and a smoke
run (37-recipe preview, print400 frame, smart-crop with protection).

Usage:
    ./setup.sh                 # full photo features, models, fonts and acceptance libraries
    ./setup.sh --no-acceptance # full photo features, skip colour/OCIO/scikit-image suites
    ./setup.sh --core          # Pillow + NumPy only for grading/framing/LUT, no models or detectors
    python3 setup_env.py --help
"""

from __future__ import annotations

import argparse
import ctypes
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
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# (filename in <venv>/models, official source URL, sha256)
MODELS = json.loads((ROOT / "config/models.json").read_text(encoding="utf-8"))["download"]

# YOLOX ships in the repo (models/); setup only verifies it.
YOLOX = (
    ROOT / "models" / "object_detection_yolox_2022nov.onnx",
    "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063",
)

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

# Headless Linux fallback: libglvnd EGL/GLES stubs (Ubuntu 24.04 amd64 build,
# byte-identical to the libraries in the reference venv). Only used when the
# system has no libEGL/libGLES; a desktop install normally provides them via
# the graphics stack (Debian/Ubuntu: sudo apt install libegl1 libgles2).
EGL_DEBS = [
    (
        "https://archive.ubuntu.com/ubuntu/pool/main/libg/libglvnd/"
        "libegl1_1.7.0-1build1_amd64.deb",
        "e549f7776216f7bd3b1c216729fb40a97a562e2eb7c563cde632b4931f9a4e57",
    ),
    (
        "https://archive.ubuntu.com/ubuntu/pool/main/libg/libglvnd/"
        "libgles2_1.7.0-1build1_amd64.deb",
        "9dec2d79a2eebb80522f7cce77995f7a8ded22f0e3916f13353d066c62f97fac",
    ),
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, dest: Path, expected: str) -> None:
    if dest.is_file() and sha256(dest) == expected:
        print(f"  ok (cached, sha256 verified) {dest.name}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    print(f"  downloading {dest.name} <- {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "van-cinematic-gr-photo setup"})
    with urllib.request.urlopen(request, timeout=120) as response, part.open("wb") as out:
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
    actual = sha256(part)
    if actual != expected:
        part.unlink(missing_ok=True)
        raise SystemExit(
            f"sha256 mismatch for {dest.name}: got {actual}, expected {expected}. "
            "Refusing to install an unverified file."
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


def egl_loadable(venv: Path) -> bool:
    folder = venv / "usr" / "lib" / "x86_64-linux-gnu"
    for lib in ("libEGL.so.1", "libGLESv2.so.2"):
        try:
            ctypes.CDLL(str(folder / lib) if (folder / lib).exists() else lib)
        except OSError:
            return False
    return True


def extract_deb(deb_bytes: bytes, venv: Path) -> None:
    """Extract the usr/ tree of a .deb (ar archive) into the venv."""
    if not deb_bytes.startswith(b"!<arch>\n"):
        raise ValueError("not a .deb archive")
    offset = 8
    data = None
    data_name = ""
    while offset + 60 <= len(deb_bytes):
        header = deb_bytes[offset : offset + 60]
        name = header[0:16].decode("ascii", "replace").strip().rstrip("/")
        size = int(header[48:58].decode("ascii").strip())
        body = deb_bytes[offset + 60 : offset + 60 + size]
        if name.startswith("data.tar"):
            data, data_name = body, name
            break
        offset += 60 + size + (size % 2)
    if data is None:
        raise ValueError("no data.tar member in .deb")
    if data_name.endswith(".zst"):
        # Ubuntu .debs use zstd, which tarfile cannot read before Python 3.14.
        tool = shutil.which("unzstd") or shutil.which("zstd")
        if not tool:
            raise ValueError("data.tar.zst needs unzstd/zstd on PATH")
        cmd = [tool, "-d", "-c", "-q"] if tool.endswith("unzstd") else [tool, "-d", "-c", "-q"]
        data = subprocess.run(cmd, input=data, capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
        for member in tar.getmembers():
            rel = member.name.removeprefix("./")
            if not rel.startswith("usr/") or ".." in Path(rel).parts:
                continue
            dest = venv / rel
            if member.isdir():
                dest.mkdir(parents=True, exist_ok=True)
            elif member.issym():
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.unlink(missing_ok=True)
                dest.symlink_to(member.linkname)
            elif member.isfile():
                dest.parent.mkdir(parents=True, exist_ok=True)
                source = tar.extractfile(member)
                if source is not None:
                    dest.write_bytes(source.read())


def ensure_egl(venv: Path) -> None:
    if sys.platform != "linux":
        return
    if egl_loadable(venv):
        print("  ok EGL/GLES loadable")
        return
    if platform.machine() not in ("x86_64", "AMD64"):
        print(
            "  WARNING: libEGL/libGLES missing and no bundled fallback for "
            f"{platform.machine()}. Install them with your package manager "
            "(Debian/Ubuntu: sudo apt install libegl1 libgles2), otherwise "
            "MediaPipe face/hand protection will not run."
        )
        return
    print("  libEGL/libGLES missing; unpacking libglvnd stubs into the venv")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            for url, expected in EGL_DEBS:
                deb = Path(tmp) / url.rsplit("/", 1)[-1]
                download(url, deb, expected)
                extract_deb(deb.read_bytes(), venv)
    except Exception as exc:
        print(f"  WARNING: could not unpack EGL/GLES stubs ({exc})")
    if egl_loadable(venv):
        print("  ok EGL/GLES loadable (venv usr/lib)")
    else:
        print(
            "  WARNING: EGL/GLES still not loadable. Install system packages "
            "(Debian/Ubuntu: sudo apt install libegl1 libgles2)."
        )


def ensure_font(venv: Path, mode: str) -> bool:
    """Return True when a font was downloaded into the venv."""
    if mode == "never":
        return False
    if mode == "auto" and any(Path(p).is_file() for p in SYSTEM_FONTS):
        print("  ok system CJK font found, skipping font download")
        return False
    for name, url, expected in FONT_FILES:
        download(url, venv / "fonts" / name, expected)
    return True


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


def check_target(venv, python, allow_python=False):
    """Inspect the actual target before pip, including an existing venv."""
    probe = ("import json,platform,struct,sys; print(json.dumps([list(sys.version_info[:2]),"
             "platform.machine(),8*struct.calcsize('P'),sys.prefix,sys.base_prefix]))")
    version,arch,bits,prefix,base=json.loads(subprocess.check_output(
        [str(python),"-I","-c",probe],text=True))
    print("Target",prefix,"Python",version,arch,bits)
    if Path(prefix).resolve()!=venv.resolve() or prefix==base:
        raise SystemExit("target must be an isolated venv at the requested location")
    if version!=[3,12] and not allow_python:
        raise SystemExit("target venv requires Python 3.12")
    if bits!=64:
        raise SystemExit("64-bit Python is required for the supported model environment")
    print("Free MiB",shutil.disk_usage(venv).free//2**20)
    print("Target packages",subprocess.check_output(
        [str(python),"-m","pip","list","--disable-pip-version-check","--format=freeze"],text=True))
    print("Model directory",venv/"models")
    print("Font",any(Path(p).is_file() for p in SYSTEM_FONTS) or (venv/"fonts").exists())
    if sys.platform=="linux":
        print("EGL/GLES",egl_loadable(venv))
    for name,_,digest in MODELS:
        path=venv/"models"/name
        if path.is_file():
            print(name,"verified" if sha256(path)==digest else "needs replacement")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect",action="store_true",help="read-only existing target inspection")
    parser.add_argument("--venv", type=Path, default=ROOT / ".venv",
                        help="venv directory (default: ./.venv)")
    parser.add_argument("--matting", action="store_true", help="install the optional secondary MODNet portrait matte")
    parser.add_argument("--depth",action="store_true",help="also install optional MiDaS small for --depth-map auto")
    parser.add_argument("--core", action="store_true",
                        help="install Pillow + NumPy only for grading/framing/LUT; skip models, font, EGL and acceptance")
    parser.add_argument("--no-acceptance", action="store_true",
                        help="install the full photo runtime and detector models, skipping colour-science/OpenColorIO/scikit-image suites")
    parser.add_argument("--font", choices=("auto", "always", "never"), default="auto",
                        help="CJK font for preview labels (default: auto)")
    parser.add_argument("--skip-smoke", action="store_true",
                        help="skip the preview/frame/smart-crop smoke run")
    parser.add_argument("--allow-python", action="store_true",
                        help="allow a Python other than 3.12 (untested pins)")
    args = parser.parse_args()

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
        if not python.is_file():
            parser.error("no interpreter in target")
        check_target(venv,python,args.allow_python)
        run([str(python),"-m","pip","check"])
        if not args.core:
            sys.path.insert(0,str(ROOT/"scripts"))
            import depth_config, matte_config
            for config,required in ((depth_config,args.depth),(matte_config,args.matting)):
                asset=venv/"models"/config.MODEL
                valid=asset.is_file() and sha256(asset)==config.SHA
                print(config.MODEL,"verified" if valid else "missing or invalid")
                if required and not valid:
                    raise SystemExit("missing or corrupt requested model "+config.MODEL)
            run([str(python),str(ROOT/"scripts"/"cinematic_frame.py"),"--self-check","--strict",
                 *(["--full-models"] if args.depth and args.matting else [])])
        else:
            run([str(python),"-I","-c","import numpy, PIL.Image"])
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

    check_target(venv,python,args.allow_python)
    if args.core:
        requirements = ROOT / "requirements.txt"
    elif args.no_acceptance:
        requirements = ROOT / "requirements-full.txt"
    else:
        requirements = ROOT / "requirements-acceptance.txt"
    print(f"Installing pinned dependencies from {requirements.name}")
    run([str(python), "-m", "pip", "install", "--disable-pip-version-check",
         "-r", str(requirements)])

    font_downloaded = False
    if not args.core:
        print("Models ->", venv / "models")
        for name, url, expected in MODELS:
            download(url, venv / "models" / name, expected)
        if args.depth:
            sys.path.insert(0,str(ROOT/"scripts"))
            from depth_config import MODEL, SHA
            download("https://github.com/isl-org/MiDaS/releases/download/v2_1/model-small.onnx",
                     venv/"models"/MODEL,SHA)
        if args.matting:
            run([str(python),"-m","pip","install","--disable-pip-version-check","onnxruntime==1.22.1"])
            sys.path.insert(0,str(ROOT/"scripts"))
            import matte_config
            download("https://huggingface.co/Xenova/modnet/resolve/fa2fa546052fba4c08921230a26cc69a333fca12/onnx/model.onnx",
                     venv/"models"/matte_config.MODEL,matte_config.SHA)
        yolox, yolox_sha = YOLOX
        if not yolox.is_file() or sha256(yolox) != yolox_sha:
            raise SystemExit(f"repo model missing or corrupted: {yolox}")
        print(f"  ok (sha256 verified) {yolox.name} (in repo models/)")
        print("CJK font for preview labels")
        font_downloaded = ensure_font(venv, args.font)
        print("EGL/GLES for MediaPipe")
        ensure_egl(venv)

    run([str(python),"-m","pip","check"])
    print("Self-check")
    report = self_check(python)
    if not args.core and "CJK False" in report and not font_downloaded and args.font != "never":
        print("System font lacks the preview glyphs; downloading Noto Sans SC")
        ensure_font(venv, "always")
        report = self_check(python)

    if not args.core:
        required = ["yolox inference OK","segmentation inference OK","CMS True", "CJK True", "cv2 4.11.0", "mediapipe 1.5.0"]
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

    if not args.skip_smoke and not args.core:
        print("Smoke run (37-recipe preview + print400 frame + smart-crop)")
        smoke(python)

    print("\nSetup complete.")
    print(f'  PY="{python}"')
    print('  "$PY" scripts/cinematic_frame.py input.jpg --mode preview -o preview.png')
    print('  "$PY" scripts/cinematic_frame.py input.jpg --format xpan --recipe auto -o out.jpg')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
