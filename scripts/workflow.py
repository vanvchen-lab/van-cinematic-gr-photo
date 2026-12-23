"""Plan expansion and persist portable edit settings, never shell commands."""
import json
import hashlib
import sys
from pathlib import Path
from safeguards import budget, target
from expansion import steps
from photo_config import FORMATS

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
    return dict(fields, requested_mode=args.mode, explicit=sorted(args.explicit))


def preflight(size, ratio, args):
    w,h = target(size, ratio)
    vertical = h > size[1]
    path = steps(size[1], h) if vertical else steps(size[0], w)
    sizes = [(w,n) if vertical else (n,h) for n in path]
    width = args.width or w
    if width > w:
        raise ValueError(f"--width would upscale final canvas beyond {w}px")
    height = round(width/ratio) if args.width else h
    fmt = FORMATS[args.format]
    scale = args.bar_scale if args.bar_scale is not None else (1 if args.presentation=="phone" else .25)
    factor = fmt["bar"]/(1-2*fmt["bar"])
    if fmt["matte"]:
        output = width+2*round(width*factor), height+2*round(height*factor)
    else:
        output = width, height+2*round(height*factor*scale)
    if args.presentation == "phone":
        sizes.append(output)
        output = output[::-1]
    for dims in [*sizes, output]:
        try:
            budget(dims)
        except ValueError as exc:
            raise ValueError(f"expansion budget: final {w}x{h}, output {output}, "
                             f"blocked at {dims}; keep original, check --narrow-bands or plan a separate smaller working copy") from exc
    return {"final": [w,h], "output": output, "steps": path}


def event(state, **data):
    print("result_json="+json.dumps(dict(state=state, **data)),file=sys.stderr)


def decision(log):
    for line in reversed(log.splitlines()):
        if line.startswith("decision_json="):
            return json.loads(line.partition("=")[2])
    raise ValueError("missing decision record")
