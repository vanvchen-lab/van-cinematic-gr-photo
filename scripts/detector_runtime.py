"""Version gate for the privacy-pinned local detector SDK.

Read distribution metadata before importing the native package. A newer,
telemetry-enabled SDK must not be started by a direct CLI invocation.
This guard is not an operating-system egress barrier.
"""
from functools import lru_cache
from importlib import import_module, metadata

MP_VERSION = "0.10.21"


@lru_cache(maxsize=1)
def mediapipe():
    try:
        installed = metadata.version("mediapipe")
    except metadata.PackageNotFoundError as exc:
        raise ImportError("MediaPipe missing; install the verified full runtime in a new venv") from exc
    if installed != MP_VERSION:
        raise RuntimeError(
            f"MediaPipe {installed} was not imported: this skill requires the "
            f"privacy-pinned official {MP_VERSION} SDK. Use a fresh verified venv."
        )
    module = import_module("mediapipe")
    if getattr(module, "__version__", None) != MP_VERSION:
        raise RuntimeError("MediaPipe module and distribution versions disagree; detector disabled")
    return module
