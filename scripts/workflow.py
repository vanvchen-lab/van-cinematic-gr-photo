"""Plan expansion and persist portable edit settings, never shell commands."""
import json
import hashlib
import sys
from pathlib import Path
from safeguards import budget, target
from expansion import steps
from photo_config import COMPOSITION, FORMATS, border_pixels, presentation_scale, rotate_delivery

FIELDS = """recipe rich finish strength grain auto_strength presentation bar_scale deliver_rotate
width format screen_size hdf drc clarity vignette legacy original_gamut
subject_style subject_original strip_bars photo_rect straighten subject_rect
choice_log narrow_bands depth_compose focal_rect gray_point colour_point grid look_direction""".split()
MASKS = ("focus_mask", "depth_map", "subject_mask", "subject_trimap")


def task(args):
    fields = {k: getattr(args,k) for k in FIELDS}
    fields["assets"]={}
    for k in (*MASKS, "input", "output", "preferences"):
        value = getattr(args, k)
        fields[k] = Path(value).name if value else None
        if value and k not in ("input","output") and str(value)!="auto":
            with Path(value).open("rb") as stream:
                fields["assets"][k]=hashlib.file_digest(stream,"sha256").hexdigest()
    # Never serialize detection boxes into portable jobs. Re-detect the
    # verified original region when grading a completed studio expansion.
    return dict(fields, requested_mode=args.mode, explicit=sorted(args.explicit),
                protect_source=bool(args.smart_crop and args.require_protection))


def preflight(size, ratio, args):
    w,h = target(size, ratio)
    vertical = h > size[1]
    path = steps(size[1], h) if vertical else steps(size[0], w)
    sizes = [(w,n) if vertical else (n,h) for n in path]
    width = args.width or w
    if width > w:
        raise ValueError(f"--width would upscale final canvas beyond {w}px")
    # A full-width crop is never resampled by framing.compose. A second
    # ratio rounding would change some portrait heights by one pixel.
    height = max(1, round(width / ratio)) if width != w else h
    bw, bh = border_pixels((width, height), args.format, presentation_scale(args))
    output = width + 2 * bw, height + 2 * bh
    if rotate_delivery(args):
        sizes.append(output)
        output = output[::-1]
    for dims in [*sizes, output]:
        try:
            budget(dims)
        except ValueError as exc:
            raise ValueError(f"expansion budget: final {w}x{h}, output {output}, "
                             f"blocked at {dims}; keep original, check --narrow-bands or plan a separate smaller working copy") from exc
    return {"final": [w,h], "output": output, "steps": path,
            **expansion_area(size, (w,h), args.format)}


def expansion_area(source, final, fmt):
    """Report both denominators, independently of bars or display rotation."""
    area=source[0]*source[1]
    result=final[0]*final[1]
    added=max(0,result-area)
    review=added>COMPOSITION["expansion_review_ratio"]*area
    report=dict(added_ratio=round(added/area,6),
                generated_share=round(added/result,6), expansive=review)
    if review:
        peer={"xpan":"univisium","univisium":"xpan",
              "portrait20":"portrait195","portrait195":"portrait20"}[fmt]
        w,h=target(source,FORMATS[peer]["ratio"])
        if w*h<result:
            report["alternative"]=dict(format=peer,added_ratio=round((w*h-area)/area,6))
    return report


def event(state, **data):
    print("result_json="+json.dumps(dict(state=state, **data)),file=sys.stderr)


def decision(log):
    for line in reversed(log.splitlines()):
        if line.startswith("decision_json="):
            return json.loads(line.partition("=")[2])
    raise ValueError("missing decision record")
