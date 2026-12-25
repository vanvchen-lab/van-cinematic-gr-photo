"""Local crop constraints and seam diagnostics. Optional imports stay lazy."""

import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from composition import _bands, _attention, choose, CropConflict, structure_risk
from photo_config import MODELS

FILES = MODELS["detectors"]


def models():
    return Path(os.getenv("VAN_MODEL_DIR") or Path(sys.prefix) / "models")


def model_bytes(path):
    """Read native model data before handing it to a C++ runtime.

    MediaPipe's Windows file loader can reject an otherwise valid model when
    any parent directory contains non-ASCII characters.  Passing the verified
    bytes keeps the skill usable from ordinary Windows folders such as
    ``Desktop\\照片skill`` while preserving the existing model directory
    contract and hash checks.
    """
    import hashlib
    expected = {name: sha for name, _, sha in MODELS["download"]}
    blob = path.read_bytes()
    if hashlib.sha256(blob).hexdigest() != expected.get(path.name):
        raise ValueError("invalid detector model " + path.name)
    return blob


def native():
    from native_runtime import require, EGL
    require(EGL)


def diagnostics(full=False):
    import matching
    import subject_colour
    probe = Image.new("RGB",(128,128),(105,110,120))
    import hashlib
    ok=True
    bundled, pinned = MODELS["bundled_yolox"]
    assets = [(models()/name, expected) for name, _, expected in MODELS["download"]]
    assets.append((Path(__file__).resolve().parents[1]/"models"/bundled, pinned))
    for path, expected in assets:
        filename = path.name
        if filename.endswith(".LICENSE"):
            continue
        try:
            with path.open("rb") as stream:
                valid=hashlib.file_digest(stream,"sha256").hexdigest()==expected
        except OSError:
            valid=False
        if not valid:
            print("invalid model",path)
            ok=False
    checks=[("probe_"+kind,lambda key=kind: list(infer(probe,key))) for kind in FILES]
    import portrait_matte
    model=models()/portrait_matte.MODEL
    if model.is_file():
        checks.append(("modnet",lambda: portrait_matte.infer(probe,model)))
    from depth_config import MODEL
    if (models()/MODEL).is_file():
        import optics
        ramp=Image.linear_gradient("L").resize(probe.size)
        lock=Image.new("L",probe.size)
        lock.paste(255,(32,32,96,96))
        checks.append(("midas",lambda: optics.estimate(ramp.convert("RGB"),lock)))
    for label, path in (("modnet", model), ("midas", models()/MODEL)):
        if not path.is_file():
            print(label, "missing", path, "required" if full else "optional")
            if full:
                ok = False
    for name, check in checks+[("yolox",lambda: matching.person_area(probe)),
                        ("segmentation",lambda: subject_colour.person_mask(probe,probe=True))]:
        try:
            check()
            print(name,"inference OK")
        except Exception as exc:
            ok=False
            print(name,"unavailable",exc)
    for kind, name in FILES.items():
        print(kind, models() / name, (models() / name).is_file())
    if sys.platform == "linux":
        try:
            native()
            print("EGL/GLES OK")
        except OSError as exc:
            print("EGL/GLES", exc)
            ok=False
    else:
        print("Linux EGL/GLES not applicable on", sys.platform)
    import importlib

    for module in ("cv2", "mediapipe"):
        try:
            if module == "mediapipe":
                from detector_runtime import mediapipe as load_mediapipe
                runtime = load_mediapipe()
            else:
                runtime = importlib.import_module(module)
            print(module, runtime.__version__)
        except Exception as exc:
            print(module, exc)
            ok=False
    return ok


@dataclass
class Detection:
    status: str
    boxes: list
    reason: str = ""
    cues: tuple = ()
    raw_faces: tuple = ()


class FaceBox(tuple):
    """Box compatible with callers that unpack four coordinates."""


def head_turn(eye1,eye2,nose):
    # Project the nose onto the eye baseline to compensate for roll.
    left,right=sorted((np.asarray(eye1),np.asarray(eye2)),key=lambda pt:pt[0])
    axis=right-left
    if axis[0]<5 or abs(axis[1])>.6*axis[0]:
        return None
    offset=(np.asarray(nose)-(left+right)/2)@axis/(axis@axis)
    return "right" if offset>.18 else "left" if offset<-.18 else None


def infer(im, kind):
    path = models() / FILES[kind]
    if not path.is_file():
        raise FileNotFoundError(path)
    w, h = im.size
    if kind == "yunet":
        from native_runtime import opencv
        cv2 = opencv()

        thumb = im.copy()
        thumb.thumbnail((1600, 1600))
        # OpenCV 4.11 provides the ONNX buffer overload. Avoid path decoding
        # in the native loader even if both the model and TEMP are Unicode.
        detector = cv2.FaceDetectorYN.create("onnx", model_bytes(path), b"", thumb.size, 0.8)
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
    from detector_runtime import mediapipe as load_mediapipe
    mp = load_mediapipe()
    from mediapipe.tasks.python import BaseOptions, vision

    image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.asarray(im).copy())
    base = BaseOptions(model_asset_buffer=model_bytes(path))
    if kind == "face":
        opts = vision.FaceDetectorOptions(base_options=base)
        with vision.FaceDetector.create_from_options(opts) as detector:
            for face in detector.detect(image).detections:
                a = face.bounding_box
                box = FaceBox((
                    a.origin_x,
                    a.origin_y,
                    a.origin_x + a.width,
                    a.origin_y + a.height,
                ))
                points=[(p.x*w,p.y*h) for p in (face.keypoints or [])[:3]]
                if len(points)==3 and np.isfinite(points).all():
                    box.cue=(head_turn(*points),float((points[0][1]+points[1][1])/2))
                yield box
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
        boxes,cues,raw = [],[],[]
        try:
            for result in infer(im, kind):
                l,t,r,b = result
                cue=getattr(result,"cue",None)
                if cue and t<cue[1]<b:
                    cues.append(cue)
                if not (max(0, l) < min(w, r) and max(0, t) < min(h, b)):
                    raise ValueError("invalid detector bounds")
                if kind in ("face","yunet"):
                    raw.append((l,t,r,b))
                dx, dy = (r - l) * 0.15, (b - t) * 0.15
                box = (
                    max(0, math.floor(l - dx)),
                    max(0, math.floor(t - dy)),
                    min(w, math.ceil(r + dx)),
                    min(h, math.ceil(b + dy)),
                )
                boxes.append(box)
                print(f"{kind}={box}", file=sys.stderr)
            results[kind] = Detection("ok", boxes,cues=tuple(cues),raw_faces=tuple(raw))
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
        "hand" not in results or results["hand"].status != "ok"
        or not any(results[k].status == "ok" for k in ("face", "yunet") if k in results)
    ):
        raise ValueError("face and hand protection required")
    return [box for result in results.values() for box in result.boxes]


def lines(canvas, k, n):
    """Compare line intercepts and angles on independent strips at x=k."""
    n = min(n, 160)
    if n < 32 or canvas.height < 16:
        return None
    try:
        from native_runtime import opencv
        cv2 = opencv()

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


