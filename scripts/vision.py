"""Local crop constraints and seam diagnostics. Optional imports stay lazy."""
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter


def detect(im):
    boxes = []
    try:
        import ctypes
        native = Path(sys.prefix) / "usr/lib/x86_64-linux-gnu"
        for lib in ("libEGL.so.1", "libGLESv2.so.2"):
            if (native / lib).exists():
                ctypes.CDLL(str(native / lib))
        import mediapipe as mp
        from mediapipe.tasks.python import vision
        from mediapipe.tasks.python import BaseOptions
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.asarray(im).copy())
    except Exception as exc:
        print(f"WARNING MediaPipe unavailable: {exc}", file=sys.stderr)
        return boxes

    models = Path(sys.prefix) / "models"
    w, h = im.size

    def keep(kind, l, t, r, b):
        dx, dy = (r-l)*0.15, (b-t)*0.15
        box = (max(0, math.floor(l-dx)), max(0, math.floor(t-dy)),
               min(w, math.ceil(r+dx)), min(h, math.ceil(b+dy)))
        boxes.append(box)
        print(f"{kind}={box}", file=sys.stderr)

    try:
        opts = vision.FaceDetectorOptions(base_options=BaseOptions(
            model_asset_path=str(models / "blaze_face_short_range.tflite")))
        with vision.FaceDetector.create_from_options(opts) as detector:
            for face in detector.detect(image).detections:
                a = face.bounding_box
                keep("face", a.origin_x, a.origin_y, a.origin_x+a.width, a.origin_y+a.height)
    except Exception as exc:
        print(f"WARNING face detector unavailable: {exc}", file=sys.stderr)
    try:
        opts = vision.HandLandmarkerOptions(num_hands=8, base_options=BaseOptions(
            model_asset_path=str(models / "hand_landmarker.task")))
        with vision.HandLandmarker.create_from_options(opts) as detector:
            for hand in detector.detect(image).hand_landmarks:
                xs, ys = zip(*((p.x*w, p.y*h) for p in hand))
                keep("hand", min(xs), min(ys), max(xs), max(ys))
    except Exception as exc:
        print(f"WARNING hand detector unavailable: {exc}", file=sys.stderr)
    return boxes


def choose(im, ratio, boxes):
    w, h = im.size
    if w == round(h*ratio) or h == round(w/ratio):
        return (0, 0, w, h)
    axis = 0 if w > h*ratio else 1
    length = im.size[axis]
    span = int(h*ratio) if axis == 0 else max(1, int(w/ratio))
    travel = length - span
    low = max([0] + [b[axis+2]-span for b in boxes])
    high = min([travel] + [b[axis] for b in boxes])
    if low > high:
        raise ValueError("protected regions cannot fit; use outpaint-canvas or pad")

    # Collapse the saliency map along the dimension preserved in full.
    thumb = im.copy()
    thumb.thumbnail((512, 512), Image.Resampling.BILINEAR)
    rgb = np.asarray(thumb, dtype=float)
    detail = abs(rgb - np.asarray(thumb.filter(ImageFilter.GaussianBlur(3))))
    contrast = abs(rgb - rgb.mean((0, 1)))
    mass = (detail + 0.4*contrast).sum((axis, 2))
    edges = np.linspace(0, length, len(mass)+1)
    integral = np.r_[0, mass.cumsum()]
    starts = np.arange(low, high+1)
    score = np.interp(starts+span, edges, integral) - np.interp(starts, edges, integral)
    score -= max(1, integral[-1])*0.025*((starts-travel/2)/travel)**2
    start = int(starts[score.argmax()])
    return (start, 0, start+span, h) if axis == 0 else (0, start, w, start+span)


def lines(canvas, k, n):
    """Compare line intercepts and angles on independent strips at x=k."""
    n = min(n, 160)
    if n < 32 or canvas.height < 16:
        return None
    try:
        import cv2
        detector = cv2.createLineSegmentDetector()

        def segments(x):
            strip = np.asarray(canvas.crop((x, 0, x+n, canvas.height)).convert("L"))
            found = detector.detect(strip)[0]
            result = []
            if found is not None:
                for a, b, c, d in found.reshape(-1, 4).tolist():
                    if abs(c-a) < 16 or min(abs(x+a-k), abs(x+c-k)) > 6:
                        continue
                    slope = (d-b)/(c-a)
                    result.append((b+slope*(k-x-a), math.degrees(math.atan(slope))))
            return result

        left, right = segments(k-n), segments(k)
        missing = []
        for src, dst in ((left, right), (right, left)):
            for y, angle in src:
                if not any(abs(y-z) <= 4 and abs(angle-other) <= 8 for z, other in dst):
                    missing.append(round(y))
        return len(left)+len(right), missing
    except Exception as exc:
        print(f"WARNING OpenCV unavailable: {exc}", file=sys.stderr)
        return None
