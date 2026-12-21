"""Local crop constraints and seam diagnostics. Optional imports stay lazy."""

import ctypes
import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

FILES = {
    "face": "blaze_face_short_range.tflite",
    "hand": "hand_landmarker.task",
    "yunet": "face_detection_yunet_2023mar.onnx",
}


def models():
    return Path(os.getenv("VAN_MODEL_DIR", Path(sys.prefix) / "models"))


def native():
    folder = Path(
        os.getenv("VAN_NATIVE_DIR", Path(sys.prefix) / "usr/lib/x86_64-linux-gnu")
    )
    for lib in ("libEGL.so.1", "libGLESv2.so.2"):
        ctypes.CDLL(str(folder / lib) if (folder / lib).exists() else lib)


def diagnostics():
    for kind, name in FILES.items():
        print(kind, models() / name, (models() / name).is_file())
    try:
        native()
        print("EGL/GLES OK")
    except OSError as exc:
        print("EGL/GLES", exc)
    import importlib

    for module in ("cv2", "mediapipe"):
        try:
            print(module, importlib.import_module(module).__version__)
        except Exception as exc:
            print(module, exc)


@dataclass
class Detection:
    status: str
    boxes: list
    reason: str = ""


def infer(im, kind):
    path = models() / FILES[kind]
    if not path.is_file():
        raise FileNotFoundError(path)
    w, h = im.size
    if kind == "yunet":
        import cv2

        thumb = im.copy()
        thumb.thumbnail((1600, 1600))
        detector = cv2.FaceDetectorYN.create(str(path), "", thumb.size, 0.8)
        faces = detector.detect(cv2.cvtColor(np.asarray(thumb), cv2.COLOR_RGB2BGR))[1]
        if faces is not None:
            for x, y, a, b in faces[:, :4].tolist():
                yield (
                    x * w / thumb.width,
                    y * h / thumb.height,
                    (x + a) * w / thumb.width,
                    (y + b) * h / thumb.height,
                )
        return
    try:
        native()
    except OSError:
        pass  # MediaPipe may supply its own libraries.
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.asarray(im).copy())
    base = BaseOptions(model_asset_path=str(path))
    if kind == "face":
        opts = vision.FaceDetectorOptions(base_options=base)
        with vision.FaceDetector.create_from_options(opts) as detector:
            for face in detector.detect(image).detections:
                a = face.bounding_box
                yield (
                    a.origin_x,
                    a.origin_y,
                    a.origin_x + a.width,
                    a.origin_y + a.height,
                )
    else:
        opts = vision.HandLandmarkerOptions(num_hands=8, base_options=base)
        with vision.HandLandmarker.create_from_options(opts) as detector:
            for hand in detector.detect(image).hand_landmarks:
                xs, ys = zip(*((p.x * w, p.y * h) for p in hand))
                yield min(xs), min(ys), max(xs), max(ys)


def detect(im):
    results = {}
    w, h = im.size
    for kind in FILES:
        if kind == "yunet" and (
            results["face"].status == "ok" or os.getenv("VAN_YUNET") != "1"
        ):
            continue
        boxes = []
        try:
            for l, t, r, b in infer(im, kind):
                if not (max(0, l) < min(w, r) and max(0, t) < min(h, b)):
                    raise ValueError("invalid detector bounds")
                dx, dy = (r - l) * 0.15, (b - t) * 0.15
                box = (
                    max(0, math.floor(l - dx)),
                    max(0, math.floor(t - dy)),
                    min(w, math.ceil(r + dx)),
                    min(h, math.ceil(b + dy)),
                )
                boxes.append(box)
                print(f"{kind}={box}", file=sys.stderr)
            results[kind] = Detection("ok", boxes)
            print(f"detector {kind} ok count={len(boxes)}", file=sys.stderr)
        except Exception as exc:
            status = (
                "unavailable"
                if isinstance(exc, (ImportError, FileNotFoundError))
                else "failed"
            )
            results[kind] = Detection(status, boxes, str(exc))
            print(f"WARNING {kind} detector {status}: {exc}", file=sys.stderr)
    return results


def protected(results, strict):
    if strict and (
        results["hand"].status != "ok"
        or not any(results[k].status == "ok" for k in ("face", "yunet") if k in results)
    ):
        raise ValueError("face and hand protection required")
    return [box for result in results.values() for box in result.boxes]


def _bands(profile, length):
    """Strong, separated changes in mean strip colour along the crop axis."""
    n = len(profile)
    radius = max(1, n // 24)
    prefix = np.vstack([np.zeros(3), profile.cumsum(0)])
    i = np.arange(radius, n - radius + 1)
    delta = abs(prefix[i+radius] - 2*prefix[i] + prefix[i-radius]).mean(1) / radius
    cuts = [0, n]
    for k in np.argsort(-delta, kind="stable"):
        if delta[k] < 22 or len(cuts) == 5:
            break
        if min(abs(i[k]-c) for c in cuts) >= .14*n:
            cuts.append(int(i[k]))
    return np.array(sorted(cuts)) * length / n


def choose(im, ratio, boxes, focal=None, *, report=None):
    w, h = im.size
    if focal is not None:
        l, t, r, b = focal
        if not (0 <= l < r <= w and 0 <= t < b <= h):
            raise ValueError("invalid --focal-rect for corrected input")
    if w == round(h * ratio) or h == round(w / ratio):
        if report is not None:
            report.clear()
            report.update(axis=None, bands=[], retained=1., review=False, suggest="keep")
        return (0, 0, w, h)
    axis = 0 if w > h * ratio else 1
    length = im.size[axis]
    span = max(1, int(h * ratio)) if axis == 0 else max(1, int(w / ratio))
    travel = length - span
    low = max([0] + [b[axis + 2] - span for b in boxes])
    high = min([travel] + [b[axis] for b in boxes])
    if low > high:
        raise ValueError("protected regions cannot fit; use outpaint-canvas or pad")

    # Collapse the saliency map along the dimension preserved in full.
    thumb = im.copy()
    thumb.thumbnail((512, 512), Image.Resampling.BILINEAR)
    rgb = np.asarray(thumb, dtype=float)
    detail = abs(rgb - np.asarray(thumb.filter(ImageFilter.GaussianBlur(3))))
    contrast = abs(rgb - rgb.mean((0, 1)))
    broad = abs(rgb - np.asarray(thumb.filter(ImageFilter.GaussianBlur(12))))
    mass = (detail + .45 * broad + .12 * contrast).sum((axis, 2))
    cuts = _bands(rgb.mean(axis), length)
    edges = np.linspace(0, length, len(mass) + 1)
    integral = np.r_[0, mass.cumsum()]
    starts = np.arange(low, high + 1)
    score = np.interp(starts + span, edges, integral) - np.interp(
        starts, edges, integral
    )
    retained = score / integral[-1] if integral[-1] else np.ones_like(score)
    # Saturate each band's reward once it has meaningful space in the crop.
    coverage = []
    if len(cuts) > 2:
        for left, right in zip(cuts, cuts[1:]):
            visible = np.maximum(0, np.minimum(starts+span, right) - np.maximum(starts, left))
            fraction = visible / min(right-left, span)
            coverage.append(fraction)
            score += .075 * integral[-1] * np.minimum(1, fraction / .24)
        score += .16 * integral[-1] * np.minimum(1, np.minimum.reduce(coverage) / .15)
    # Soft edge penalty and thirds rewards only within feasible starts.
    for a, b, weight in (
        (0, 0.08, -0.22),
        (0.92, 1, -0.22),
        (0.26, 0.41, 0.08),
        (0.59, 0.74, 0.08),
    ):
        score += weight * (
            np.interp(starts + b * span, edges, integral)
            - np.interp(starts + a * span, edges, integral)
        )
    score -= max(1, integral[-1]) * 0.025 * ((starts - travel / 2) / travel) ** 2
    if focal is not None:
        # Allow at most 0.5% of total saliency loss. Break coverage ties by score.
        eligible = score >= score.max() - .005 * max(1, integral[-1])
        overlap = np.maximum(0, np.minimum(starts + span, focal[axis+2])
                             - np.maximum(starts, focal[axis]))
        score[overlap < overlap[eligible].max()] = -np.inf
        score[~eligible] = -np.inf
    best = score.argmax()
    start = int(starts[best])
    if report is not None:
        review = bool(retained[best] < .55 or any(f[best] < .10 for f in coverage))
        report.clear()
        report.update(axis="xy"[axis], bands=[
            [round(l), round(r), max(0, min(start+span, round(r))-max(start, round(l)))]
            for l, r in zip(cuts, cuts[1:])],
            retained=round(float(retained[best]), 4), review=review,
            suggest="pad/outpaint" if review else "crop")
    return (start, 0, start + span, h) if axis == 0 else (0, start, w, start + span)


def lines(canvas, k, n):
    """Compare line intercepts and angles on independent strips at x=k."""
    n = min(n, 160)
    if n < 32 or canvas.height < 16:
        return None
    try:
        import cv2

        detector = cv2.createLineSegmentDetector()

        def segments(x):
            strip = np.asarray(canvas.crop((x, 0, x + n, canvas.height)).convert("L"))
            found = detector.detect(strip)[0]
            result = []
            if found is not None:
                for a, b, c, d in found.reshape(-1, 4).tolist():
                    if abs(c - a) < 16 or min(abs(x + a - k), abs(x + c - k)) > 6:
                        continue
                    slope = (d - b) / (c - a)
                    result.append(
                        (b + slope * (k - x - a), math.degrees(math.atan(slope)))
                    )
            return result

        left, right = segments(k - n), segments(k)
        missing = []
        for src, dst in ((left, right), (right, left)):
            for y, angle in src:
                if not any(
                    abs(y - z) <= 4 and abs(angle - other) <= 8 for z, other in dst
                ):
                    missing.append(round(y))
        return len(left) + len(right), missing
    except Exception as exc:
        print(f"WARNING OpenCV unavailable: {exc}", file=sys.stderr)
        return None
