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
    import matching
    import subject_colour
    probe = Image.new("RGB",(128,128),(105,110,120))
    ok=True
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
            ok=False
    return ok


@dataclass
class Detection:
    status: str
    boxes: list
    reason: str = ""
    cues: tuple = ()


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
        boxes,cues = [],[]
        try:
            for result in infer(im, kind):
                l,t,r,b = result
                cue=getattr(result,"cue",None)
                if cue and t<cue[1]<b:
                    cues.append(cue)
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
            results[kind] = Detection("ok", boxes,cues=tuple(cues))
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


def _bands(strips, length):
    """Require a change across several lanes, stronger than nearby slopes."""
    n, width, _ = strips.shape
    lanes = np.stack([part.mean(1) for part in
                      np.array_split(strips, min(width, 8), axis=1)], axis=1)
    radius = max(1, n // 24)
    prefix = np.concatenate([np.zeros_like(lanes[:1]), lanes.cumsum(0)])
    i = np.arange(radius, n - radius + 1)
    delta = abs(prefix[i+radius] - 2*prefix[i] + prefix[i-radius]).mean(2) / radius
    strength = np.median(delta, axis=1)
    # A gradual sky gradient has nearly constant slope on both sides.
    nearby = np.pad(strength, radius, mode="edge")
    peak = strength - .5*(nearby[:-2*radius] + nearby[2*radius:])
    cuts = [0, n]
    for k in np.argsort(-peak, kind="stable"):
        if peak[k] < 9 or len(cuts) == 5:
            break
        if strength[k] >= 14 and min(abs(i[k]-c) for c in cuts) >= .14*n:
            cuts.append(int(i[k]))
    return np.array(sorted(cuts)) * length / n


def _attention(thumb, length):
    """Return strip mass and saliency continuing across each possible cut."""
    rgb = np.asarray(thumb, dtype=np.float32)
    scale = max(thumb.size) / 512
    def blur(radius):
        return np.asarray(thumb.filter(ImageFilter.GaussianBlur(max(.6, radius*scale))),
                          dtype=np.float32)
    fine, broad = blur(3), blur(12)
    # Suppress fine grain and give coherent interiors weight alongside contours.
    local = np.maximum(abs(rgb-fine)-2, 0) + .65*abs(fine-broad)
    global_diff = abs(fine-rgb.mean((0,1), dtype=np.float64))
    energy = (local + .08*global_diff).mean(2)
    mass = energy.sum(1, dtype=float)
    # Measure overlap on opposite sides, excluding the original outer edges.
    n = len(mass)
    d = max(1, round(n*.012))
    crossing = np.zeros(n+1)
    crossing[d:n-d+1] = np.minimum(energy[:n-2*d+1], energy[2*d-1:]).sum(1)
    # Fine texture running through the cut (hair, branches, lettering) can
    # disappear from the overlap term when the two samples are out of phase.
    if rgb.shape[1] > 1:
        texture = abs(np.diff(rgb, axis=1)).mean((1,2))
        smoothed = np.convolve(np.pad(texture, d, mode="edge"),
                               np.ones(2*d)/(2*d), mode="valid")
        crossing += .75 * np.minimum(smoothed / max(3., texture.mean()), 3) * mass.mean()
    crossing[1:d] = crossing[d]
    crossing[n-d+1:n] = crossing[n-d]
    crossing[0] = crossing[-1] = 0
    return mass, crossing, _bands(rgb, length)


class CropConflict(ValueError):
    """Required regions cannot share a single crop."""


def choose(im, ratio, boxes, focal=None, *, report=None, faces=(), direction=None, eyes=()):
    w, h = im.size
    if focal is not None:
        l, t, r, b = focal
        if not (0 <= l < r <= w and 0 <= t < b <= h):
            raise ValueError("invalid --focal-rect for corrected input")
    if w == round(h * ratio) or h == round(w / ratio):
        if report is not None:
            report.clear()
            report.update(axis=None, bands=[], cut_risk=[0., 0.], reasons=[], retained=1., review=False, suggest="keep")
        return (0, 0, w, h)
    axis = 0 if w > h * ratio else 1
    length = im.size[axis]
    span = max(1, int(h * ratio)) if axis == 0 else max(1, int(w / ratio))
    travel = length - span
    low = max([0] + [b[axis + 2] - span for b in boxes])
    high = min([travel] + [b[axis] for b in boxes])
    if low > high:
        raise CropConflict("protected regions cannot fit; start outpaint-canvas")

    # Keep the travel axis vertical before Pillow rounds each resize pass.
    thumb = im.copy() if axis == 1 else im.transpose(Image.Transpose.TRANSPOSE)
    thumb.thumbnail((512, 512), Image.Resampling.BILINEAR)
    mass, crossing, cuts = _attention(thumb, length)
    edges = np.linspace(0, length, len(mass) + 1)
    integral = np.r_[0, mass.cumsum()]
    starts = np.arange(low, high + 1)
    score = np.interp(starts + span, edges, integral) - np.interp(
        starts, edges, integral
    )
    retained = score / integral[-1] if integral[-1] else np.ones_like(score)
    # Compare crossing energy with a typical retained strip, cap outliers.
    reference = max(1., integral[-1] / len(mass))
    risks = [np.interp(pos, edges, crossing) / reference
             for pos in (starts, starts+span)]
    # An unavoidable texture floor should not reward snapping to an outer edge.
    # Keep absolute risks for review, even when every candidate is risky.
    floor = crossing[1:-1].min() / reference if len(mass) > 1 else 0.
    score -= .025 * integral[-1] * sum(np.clip(r - floor, 0, 4) for r in risks)
    # Saturate each band's reward once it has meaningful space in the crop.
    coverage = []
    if len(cuts) > 2:
        for left, right in zip(cuts, cuts[1:]):
            visible = np.maximum(0, np.minimum(starts+span, right) - np.maximum(starts, left))
            fraction = visible / min(right-left, span)
            coverage.append(fraction)
            score += .075 * integral[-1] * np.minimum(1, fraction / .24)
        score += .22 * integral[-1] * np.minimum(1, np.minimum.reduce(coverage) / .15)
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
    if boxes:
        # Prefer breathing room at newly cut borders. Never require space
        # beyond an existing edge. A small subject can also anchor a third.
        left = min(b[axis] for b in boxes)
        right = max(b[axis+2] for b in boxes)
        headroom = np.where(starts==0,1.,(left-starts)/span)
        trailing = np.where(starts==travel,1.,(starts+span-right)/span)
        balance = np.minimum(headroom,trailing)
        norm = max(1.,integral[-1])
        score -= .105*norm*np.maximum(0,1-balance/.065)**2
        if right-left < .52*span:
            anchor = ((left+right)/2-starts)/span
            deviation = np.minimum(abs(anchor-1/3),abs(anchor-2/3))
            score += .025*norm*np.exp(-(deviation/.12)**2)
    if faces and boxes and axis==1:
        eye = np.median(eyes or [t+.43*(b-t) for l,t,r,b in faces])
        height = (eye-starts)/span
        score += .105*norm*np.exp(-((height-.35)/.13)**2)
    if direction and boxes and axis==0:
        cluster=faces or boxes
        anchor=(min(b[0] for b in cluster)+max(b[2] for b in cluster))/2
        location=(anchor-starts)/span
        target=.36 if direction=="right" else .64
        score += .145*norm*np.exp(-((location-target)/.17)**2)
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
        alternatives = []
        for idx in np.argsort(-score,kind="stable"):
            offset = int(starts[idx])
            if not np.isfinite(score[idx]):
                break
            if all(abs(offset-x) >= max(1,.10*span) for x in alternatives):
                alternatives.append(offset)
            if len(alternatives)==5:
                break
        reasons = []
        if retained[best] < .55:
            reasons.append("saliency")
        if any(f[best] < .10 for f in coverage):
            reasons.append("layer")
        if any(r[best] > 1.6 for r in risks):
            reasons.append("cut")
        if focal is not None and overlap[best] < focal[axis+2]-focal[axis]:
            reasons.append("focal")
        # A feasible box may still sit flush against a newly cut edge.
        margin = max(1, round(span*.015))
        if any((start > 0 and box[axis]-start < margin) or
               (start < travel and start+span-box[axis+2] < margin) for box in boxes):
            reasons.append("tight")
        review = bool(reasons)
        report.clear()
        report.update(axis="xy"[axis], reasons=reasons, alternatives=alternatives,
            cut_risk=[round(float(r[best]), 3) for r in risks], bands=[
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


def structure_risk(im,rect,report):
    """Protect broad, spatially coherent content when object detectors are silent."""
    if not report.get("axis"):
        return None
    axis=int(report["axis"]=="y")
    n=im.size[axis]
    span=rect[axis+2]-rect[axis]
    if span>=.88*n:
        return None
    if "layer" in report["reasons"] and len(report["bands"])>=3:
        return "layer"
    # Measure coherent colour structure, suppressing one-pixel noise. On
    # a smooth sky or flat wall losing area alone does not imply damage.
    sample=im.resize((96,96),Image.Resampling.BOX).filter(ImageFilter.GaussianBlur(1.4))
    a=np.asarray(sample,np.float32)
    if axis==0:
        a=a.transpose(1,0,2)
    if np.mean(a.std(axis=(0,1)))<10:
        return None
    if report["retained"]<.55 and max(report["cut_risk"])>.8:
        return "saliency"
    # A cut through a bounded shape typically spans two or more transitions
    # across the boundary. A straight horizon or gentle gradient need not.
    for position in (rect[axis],rect[axis+2]):
        if not 0<position<n:
            continue
        k=round(position*96/n)
        strip=a[max(0,k-2):k+3].mean(axis=0)
        strong=(abs(strip[4:]-strip[:-4]).mean(axis=1)>22).nonzero()[0]
        if (len(strong)>1 and strong[-1]-strong[0]>=18
                and (report["retained"]<.69 or report["cut_risk"][int(position==rect[axis+2])]>=1.45)):
            return "edge"
    return None
