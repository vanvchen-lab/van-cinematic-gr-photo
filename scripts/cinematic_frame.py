#!/usr/bin/env python3
"""van cinematic + Ricoh GR photo framing/grading.

Deterministic grade + letterbox measured from van's 20 reference photos:
  xpan      content 2.66:1, black bars top/bottom each 16.6% of 9:16 canvas
  univisium content 2:1,    charcoal matte border ~5.5% on a 2:1 canvas
Outpaint mode writes a canvas + mask (white = generate) + prompt file.
Requires Pillow + numpy.
"""
import argparse, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter

FORMATS = {
    # content_ratio, bar fraction of canvas height (landscape view), matte
    "xpan": dict(ratio=2.66, bar=0.166, matte=False),
    "univisium": dict(ratio=2.0, bar=0.055, matte=True),
}
RECIPES = {
    # exposure EV, saturation, contrast S strength, shadow teal, highlight warm, grain
    "positive": dict(ev=-0.55, sat=1.18, s=0.42, teal=0.55, warm=0.55, grain=0.45),
    "negative": dict(ev=-0.35, sat=0.92, s=0.30, teal=0.40, warm=0.45, grain=0.50),
    "bleach":   dict(ev=-0.65, sat=0.68, s=0.58, teal=0.35, warm=0.30, grain=0.65),
    # 2026-12-20 73张理光参考图蒸馏新增场景配方（见 references/scene-grading.md）
    "golden":   dict(ev=-0.50, sat=1.14, s=0.44, teal=0.42, warm=0.85, grain=0.45),
    "bluehour": dict(ev=-0.40, sat=1.05, s=0.38, teal=0.80, warm=0.45, grain=0.50),
    "neon":     dict(ev=-0.70, sat=1.16, s=0.60, teal=0.55, warm=0.75, grain=0.70),
    "portrait": dict(ev=-0.32, sat=0.95, s=0.26, teal=0.25, warm=0.55, grain=0.45),
}

def strip_bars(im, thresh=22):
    a = np.asarray(im).max(axis=2)
    dark = a <= thresh
    rows = np.where(dark.mean(axis=1) < 0.98)[0]
    cols = np.where(dark.mean(axis=0) < 0.98)[0]
    if len(rows) == 0 or len(cols) == 0:
        return im
    return im.crop((int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1))

def crop_to_ratio(im, ratio, focal_y=0.5, focal_x=0.5):
    w, h = im.size
    cur = w / h
    if cur > ratio:
        nw = int(h * ratio); x = int((w - nw) * focal_x)
        return im.crop((x, 0, x + nw, h))
    nh = int(w / ratio); y = int((h - nh) * focal_y)
    return im.crop((0, y, w, y + nh))

def grade(im, recipe, strength=1.0, grain_scale=1.0, seed=7):
    r = RECIPES[recipe]
    a = np.asarray(im).astype(np.float32) / 255.0
    # exposure + S-curve (deep blacks, soft highlight rolloff)
    a = np.clip(a * (2 ** (r["ev"] * strength)), 0, 1)
    s = r["s"] * strength
    a = np.clip(a + s * a * (1 - a) * (a - 0.5) * 2, 0, 1)
    # saturation with greens muted toward olive
    lum = (0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2])[..., None]
    sat = 1 + (r["sat"] - 1) * strength
    a = np.clip(lum + (a - lum) * sat, 0, 1)
    green_dom = np.clip(a[..., 1] - np.maximum(a[..., 0], a[..., 2]), 0, 1)[..., None]
    a = np.clip(a - green_dom * np.array([0.02, 0.10, 0.04]) * strength, 0, 1)
    # split tone: teal-blue shadows, warm amber highlights
    l = lum[..., 0]
    shadow_w = np.clip(1 - l * 2.2, 0, 1)[..., None]
    high_w = np.clip((l - 0.45) * 1.8, 0, 1)[..., None]
    a = np.clip(a + shadow_w * np.array([-0.020, 0.012, 0.045]) * r["teal"] * strength * 2, 0, 1)
    a = np.clip(a + high_w * np.array([0.045, 0.018, -0.030]) * r["warm"] * strength * 2, 0, 1)
    out = Image.fromarray((a * 255).astype(np.uint8))
    # highlight glow (halation), kept subtle
    glow = out.filter(ImageFilter.GaussianBlur(radius=max(2, out.width // 240)))
    ga = np.asarray(glow).astype(np.float32) / 255.0
    oa = np.asarray(out).astype(np.float32) / 255.0
    oa = np.clip(oa + np.clip(ga - 0.55, 0, 1) * 0.18 * strength, 0, 1)
    # vignette
    h, w = oa.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    d = np.sqrt(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2) / np.sqrt(2)
    oa *= (1 - 0.28 * strength * np.clip(d - 0.45, 0, 1) ** 2)[..., None]
    # fine luminance grain, unified across the whole frame
    rng = np.random.default_rng(seed)
    g = rng.normal(0, 0.028 * r["grain"] * grain_scale, (h, w, 1)).astype(np.float32)
    oa = np.clip(oa + g * (0.35 + 0.65 * (1 - np.abs(oa - 0.5) * 2)), 0, 1)
    return Image.fromarray((oa * 255).astype(np.uint8))

def letterbox(content, fmt, bar_scale=1.0):
    f = FORMATS[fmt]; w, h = content.size
    if f["matte"]:
        # 2:1 canvas, border ~5.5% each side; content ratio already 2:1
        bw = round(w * 0.055 / 0.89); bh = round(h * 0.055 / 0.89)  # border = 5.5% of canvas
        canvas = Image.new("RGB", (w + 2 * bw, h + 2 * bh), (14, 14, 14))
        canvas.paste(content, (bw, bh)); return canvas
    # bars each 16.6% of canvas height -> bar = 0.166/(1-2*0.166) * content_h
    bar = round(h * f["bar"] / (1 - 2 * f["bar"]) * bar_scale)
    canvas = Image.new("RGB", (w, h + 2 * bar), (0, 0, 0))
    canvas.paste(content, (0, bar)); return canvas

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input"); p.add_argument("-o", "--output", required=True)
    p.add_argument("--format", choices=FORMATS, default="xpan")
    p.add_argument("--recipe", choices=RECIPES, default="positive")
    p.add_argument("--mode", choices=["frame", "outpaint-canvas"], default="frame")
    p.add_argument("--fit", choices=["crop", "pad"], default="crop")
    p.add_argument("--presentation", choices=["landscape", "phone"], default="landscape",
                   help="phone = rotate 90 CW into portrait canvas like the references")
    p.add_argument("--focal-x", type=float, default=0.5)
    p.add_argument("--focal-y", type=float, default=0.5)
    p.add_argument("--strength", type=float, default=1.0)
    p.add_argument("--grain", type=float, default=1.0)
    p.add_argument("--bar-scale", type=float, default=None, help="letterbox bar scale; default xpan landscape=0.25 (van-calibrated ~5.5%% bars), phone=1.0 (full-screen reference)")
    p.add_argument("--strip-bars", action="store_true")
    p.add_argument("--width", type=int, default=0, help="output content width px (0 = native)")
    args = p.parse_args()

    im = Image.open(args.input).convert("RGB")
    if args.strip_bars:
        im = strip_bars(im)
    ratio = FORMATS[args.format]["ratio"]

    if args.mode == "outpaint-canvas":
        # scale original to content height, center on wider canvas
        target_w = max(im.width, round(im.height * ratio))
        if target_w == im.width and im.width / im.height >= ratio:
            print("already at/above target ratio; use --mode frame", file=sys.stderr); return 2
        canvas = Image.new("RGB", (target_w, im.height), (0, 0, 0))
        mask = Image.new("L", (target_w, im.height), 255)
        x = (target_w - im.width) // 2
        canvas.paste(im, (x, 0)); mask.paste(0, (x, 0, x + im.width, im.height))
        out = Path(args.output); canvas.save(out)
        mask_path = out.with_name(out.stem + "_mask.png"); mask.save(mask_path)
        prompt_path = out.with_name(out.stem + "_prompt.txt")
        prompt_path.write_text(
            f"Outpaint to {ratio}:1. Generate ONLY the white mask area; keep the black "
            f"area pixel-identical. Continue the existing environment with identical "
            f"perspective, horizon, light direction, color temperature, depth of field "
            f"and sharpness. Cinematic Ricoh GR look: low-key, deep blacks, warm amber "
            f"highlights, teal-blue shadows, fine grain. No new people, vehicles, text "
            f"or signs. See references/prompt-templates.md for the full template.\n")
        print(f"canvas={out} {canvas.size} mask={mask_path} prompt={prompt_path} "
              f"expand_px={target_w - im.width} ({(target_w/im.width-1)*100:.0f}% wider)")
        return 0

    if args.fit == "crop":
        content = crop_to_ratio(im, ratio, args.focal_y, args.focal_x)
    else:  # pad: no crop, black-fill to ratio
        w, h = im.size
        if w / h < ratio:
            nw = round(h * ratio); content = Image.new("RGB", (nw, h), (0, 0, 0))
            content.paste(im, ((nw - w) // 2, 0))
        else:
            content = crop_to_ratio(im, ratio, args.focal_y, args.focal_x)
    if args.width and content.width != args.width:
        content = content.resize((args.width, round(args.width / ratio)), Image.LANCZOS)
    content = grade(content, args.recipe, args.strength, args.grain)
    bar_scale = args.bar_scale if args.bar_scale is not None else (1.0 if args.presentation=='phone' else 0.25)
    out_im = letterbox(content, args.format, bar_scale)
    if args.presentation == "phone":
        out_im = out_im.rotate(-90, expand=True)  # landscape top -> portrait right
    out_im.save(args.output, quality=95)
    print(f"saved={args.output} size={out_im.size} content_ratio={ratio} "
          f"format={args.format} recipe={args.recipe}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
