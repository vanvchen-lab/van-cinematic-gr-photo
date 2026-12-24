"""Load verified, venv-local Linux libraries before optional native imports.

No changes to the system loader, the user's shell, or any other application.
Loading by SONAME is preferred when the target already has a working system
library. The optional override retains its explicit local-first behaviour.
"""
import ctypes
import json
import os
from pathlib import Path
import sys
from functools import lru_cache

PACKAGES = json.loads((Path(__file__).resolve().parents[1] /
                       "config/linux-libs.json").read_text(encoding="utf-8"))
CV = ("libGL.so.1", "libglib-2.0.so.0", "libgthread-2.0.so.0")
EGL = ("libEGL.so.1", "libGLESv2.so.2")


def directory(prefix=None):
    return Path(os.getenv("VAN_NATIVE_DIR") or
                Path(prefix or sys.prefix) / "usr/lib/x86_64-linux-gnu")


def load(name, folder):
    local = folder / name
    if os.environ.get("VAN_NATIVE_DIR") and local.is_file():
        return ctypes.CDLL(str(local))
    try:
        return ctypes.CDLL(name)
    except OSError:
        if not local.is_file():
            raise
        return ctypes.CDLL(str(local))


@lru_cache(maxsize=4)
def preload(folder):
    """Try local dependencies in link order. Ignore unrelated optional groups."""
    if folder.is_dir():
        for names, _, _ in PACKAGES:
            for name in names:
                if (folder / name).is_file():
                    try:
                        load(name, folder)
                    except OSError:
                        # Report the actual failing import or required library
                        # below. CV alone need not depend on EGL and GLES.
                        pass


def require(libraries, prefix=None):
    if sys.platform == "linux":
        folder = directory(prefix)
        preload(folder)
        for library in libraries:
            load(library, folder)


def opencv():
    if sys.platform == "linux":
        preload(directory())
    import cv2
    return cv2
