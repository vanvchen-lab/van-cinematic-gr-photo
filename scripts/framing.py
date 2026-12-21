import math
import numpy as np
import sys
from PIL import Image
from photo_config import FORMATS
from safeguards import budget


MAX_BAR_SCALE = 32768
def strip_bars(im, thresh=22, rect=None):
    if rect is not None:
        x, y, r, b = rect
        if not (0 <= x < r <= im.width and 0 <= y < b <= im.height):
            raise ValueError("invalid --photo-rect for oriented input")
        return im.crop(tuple(rect))
    a = np.asarray(im).max(axis=2)

    # Require flat, paired margins with a visible transition on both sides.
    def margins(lines):
        flat = (lines.max(1) <= thresh) & (lines.std(1) < 2)
        active = np.flatnonzero(~flat)
        if not active.size:
            return 0, len(lines)
        lo, hi = int(active[0]), int(active[-1]) + 1
        if min(lo, len(lines) - hi) < 2 or abs(lo + hi - len(lines)) > max(
            3, lo * 0.15
        ):
            return 0, len(lines)
        if (
            min(lines[lo].mean(), lines[hi - 1].mean())
            < max(lines[0].mean(), lines[-1].mean()) + 5
        ):
            return 0, len(lines)
        return lo, hi

    y, b = margins(a)
    x, r = margins(a[y:b].T)
    if (x, y, r, b) == (0, 0, im.width, im.height):
        print("WARNING no paired bars detected; confirm --photo-rect manually", file=sys.stderr)
        return im
    return im.crop((x, y, r, b))

def focus_offset(distance, fraction):
    value = distance * fraction
    return math.floor(math.nextafter(value, math.inf))


def crop_to_ratio(im, ratio, focal_y=0.5, focal_x=0.5):
    w, h = im.size
    # Outpaint canvases are built at round(H*ratio); never shave a row/col off.
    if w == round(h * ratio) or h == round(w / ratio):
        print(f"manual_crop={(0, 0, w, h)}", file=sys.stderr)
        return im
    cur = w / h
    if cur > ratio:
        nw = max(1, int(h * ratio))
        x = focus_offset(w - nw, focal_x)
        print(f"manual_crop={(x, 0, x + nw, h)}", file=sys.stderr)
        return im.crop((x, 0, x + nw, h))
    nh = max(1, int(w / ratio))
    y = focus_offset(h - nh, focal_y)
    print(f"manual_crop={(0, y, w, y + nh)}", file=sys.stderr)
    return im.crop((0, y, w, y + nh))


def letterbox(content, fmt, bar_scale=1.0):
    f = FORMATS[fmt]
    w, h = content.size
    if f["matte"]:
        # 2:1 canvas, border ~5.5% each side; content ratio already 2:1
        bw = round(w * f["bar"] / (1-2*f["bar"]))
        bh = round(h * f["bar"] / (1-2*f["bar"]))  # border = 5.5% of canvas
        canvas = Image.new("RGB", budget((w + 2 * bw, h + 2 * bh)), (14, 14, 14))
        canvas.paste(content, (bw, bh))
        return canvas
    # Phone uses 16.6% per bar. Landscape defaults to 0.25 of that thickness (~5.55%).
    bar = round(h * f["bar"] / (1 - 2 * f["bar"]) * bar_scale)
    canvas = Image.new("RGB", budget((w, h + 2 * bar)), (0, 0, 0))
    canvas.paste(content, (0, bar))
    return canvas


def straighten(im, tilt):
    """Rotate by tilt degrees (PIL CCW positive) and crop inscribed rect.
    Auto tilt estimation was tested and rejected: gradient/projection
    methods were unreliable on real photos (synthetic ok, photos off by
    degrees), so the angle is judged visually by the operator."""
    if not tilt:
        return im, 0.0
    rot = im.rotate(tilt, resample=Image.BICUBIC, expand=False)
    import math

    w, h = im.size
    t = math.radians(abs(tilt))
    scale = min(
        w / (w * math.cos(t) + h * math.sin(t)), h / (h * math.cos(t) + w * math.sin(t))
    )
    cw, ch = max(1, int(w * scale)), max(1, int(h * scale))
    cw -= (w - cw) % 2 if cw > 1 else 0
    ch -= (h - ch) % 2 if ch > 1 else 0
    x = (w - cw) // 2
    y = (h - ch) // 2
    return rot.crop((x, y, x + cw, y + ch)), tilt


def safe_rect(size):
    w, h = size
    return round(.05*w), round(.10*h), w-round(.05*w), h-round(.08*h)


def composition_grid(im, kind="thirds"):
    """Overlay composition grid (thirds/golden/diagonal) for checking framing."""
    from PIL import ImageDraw

    out = im.convert("RGB").copy()
    d = ImageDraw.Draw(out)
    w, h = out.size
    col = (255, 80, 80)
    fr = [1 / 3, 2 / 3] if kind == "thirds" else [0.382, 0.618]
    if kind in ("thirds", "golden"):
        for f in fr:
            d.line([(w * f, 0), (w * f, h)], fill=col, width=2)
            d.line([(0, h * f), (w, h * f)], fill=col, width=2)
    elif kind == "fibonacci":
        # golden-ratio subdivisions + spiral arcs approximation
        x0, y0, x1, y1 = 0, 0, w, h
        for i in range(6):
            if i % 4 == 0:
                nx = x0 + (x1 - x0) * 0.618
                d.line([(nx, y0), (nx, y1)], fill=col, width=2)
                x0 = nx
            elif i % 4 == 1:
                ny = y0 + (y1 - y0) * 0.618
                d.line([(x0, ny), (x1, ny)], fill=col, width=2)
                y0 = ny
            elif i % 4 == 2:
                nx = x1 - (x1 - x0) * 0.618
                d.line([(nx, y0), (nx, y1)], fill=col, width=2)
                x1 = nx
            else:
                ny = y1 - (y1 - y0) * 0.618
                d.line([(x0, ny), (x1, ny)], fill=col, width=2)
                y1 = ny
    elif kind == "diagonal":
        d.line([(0, 0), (w, h)], fill=col, width=2)
        d.line([(w, 0), (0, h)], fill=col, width=2)
    return out


def compose(im, ratio, fit, width, fy, fx, rect=None):
    if fit == "crop":
        photo = im.crop(rect) if rect is not None else crop_to_ratio(im, ratio, fy, fx)
        if width > photo.width:
            raise ValueError(f"--width would upscale crop beyond {photo.width}px")
        if width and width != photo.width:
            photo = photo.resize((width, max(1, round(width / ratio))), Image.LANCZOS)
        print(
            f"source={im.size} content={photo.size} canvas={photo.size}",
            file=sys.stderr,
        )
        return photo, photo.size
    w = width or max(im.width, round(im.height * ratio))
    box = budget((w, max(1, round(w / ratio))))
    scale = min(1, w / im.width, box[1] / im.height)
    size = tuple(max(1, round(n * scale)) for n in im.size)
    print(f"source={im.size} content={size} canvas={box}", file=sys.stderr)
    return im.resize(size, Image.LANCZOS), box


def pad(photo, box, shade=0):
    if photo.size == box:
        return photo
    canvas = Image.new("RGB", box, (shade,) * 3)
    canvas.paste(photo, ((box[0] - photo.width) // 2, (box[1] - photo.height) // 2))
    return canvas
