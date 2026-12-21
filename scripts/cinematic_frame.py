#!/usr/bin/env python3
"""van cinematic + Ricoh GR photo framing/grading.

Deterministic grade + letterbox measured from van's 20 reference photos:
  xpan      content 2.66:1, bars each ~5.5% landscape or 16.6% phone
  univisium content 2:1,    charcoal matte border ~5.5% on a 2:1 canvas
Outpaint mode writes a canvas + mask (white = generate) + prompt file.
Requires Pillow + numpy.
"""

import argparse
import io
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from matching import rank
import expansion
from decision import shortlist, tune, clipped_tiles
from emulsion import develop
import subject_colour
from safeguards import budget, digest, prompt, staged, validate, target, screen_ratio

try:
    from PIL import ImageCms
except ImportError:
    ImageCms = None

MAX_BAR_SCALE = 32768
FORMATS = {
    # content_ratio, bar fraction of canvas height (landscape view), matte
    "portrait195": dict(ratio=6/13, bar=0, matte=False),
    "portrait20": dict(ratio=9/20, bar=0, matte=False),
    "xpan": dict(ratio=2.66, bar=0.166, matte=False),
    "univisium": dict(ratio=2.0, bar=0.055, matte=True),
}
RECIPES = {
    # exposure EV, saturation, contrast S strength, shadow teal, highlight warm, grain
    "positive": dict(
        ev=-0.79,
        sat=1.17,
        s=0.65,
        teal=0.84,
        warm=0.77,
        grain=0.43,
        mid=0.15,
        halation=0.35,
    ),
    "negative": dict(
        ev=-0.52,
        sat=0.82,
        s=0.40,
        teal=0.28,
        warm=0.85,
        grain=0.48,
        mid=0.45,
        halation=0.25,
    ),
    "bleach": dict(
        ev=-1.04,
        sat=0.66,
        s=0.99,
        teal=0.54,
        warm=0.78,
        grain=0.59,
        mid=0.0,
        halation=0.8,
    ),
    "golden": dict(
        ev=-0.69,
        sat=1.09,
        s=0.62,
        teal=0.70,
        warm=1.23,
        grain=0.43,
        mid=0.5,
        halation=0.6,
    ),
    "bluehour": dict(
        ev=-0.55,
        sat=1.01,
        s=0.54,
        teal=1.13,
        warm=0.76,
        grain=0.48,
        mid=0.1,
        halation=0.5,
    ),
    "neon": dict(
        ev=-0.69,
        sat=1.11,
        s=0.70,
        teal=0.98,
        warm=0.93,
        grain=0.61,
        mid=0.2,
        halation=1.0,
    ),
    "portrait": dict(
        ev=-0.42,
        sat=0.95,
        s=0.38,
        teal=0.44,
        warm=0.74,
        grain=0.39,
        mid=0.4,
        halation=0.3,
    ),
    "alpine": dict(
        ev=-0.48,
        sat=1.03,
        s=0.47,
        teal=0.48,
        warm=0.65,
        grain=0.41,
        mid=0.2,
        halation=0.25,
    ),
    "window": dict(
        ev=-0.72,
        sat=0.87,
        s=0.73,
        teal=0.37,
        warm=0.57,
        grain=0.46,
        mid=0.1,
        halation=0.3,
    ),
    # GR in-camera family added 2026-12-20: monochrome x2, cross process,
    # retro, direct-flash. tk = tone key (highlight/shadow pivot shift).
    "mono": dict(
        ev=-0.35,
        sat=0.0,
        s=0.55,
        teal=0.0,
        warm=0.0,
        grain=0.55,
        mid=0.0,
        halation=0.2,
        tk=0.0,
    ),
    "hardmono": dict(
        ev=-0.75,
        sat=0.0,
        s=1.05,
        teal=0.0,
        warm=0.0,
        grain=0.65,
        mid=0.0,
        halation=0.35,
        tk=-0.06,
    ),
    "cross": dict(
        ev=-0.45,
        sat=1.05,
        s=0.75,
        teal=0.9,
        warm=0.35,
        grain=0.5,
        mid=0.0,
        halation=0.4,
        tk=0.03,
    ),
    "retro": dict(
        ev=-0.25,
        sat=0.72,
        s=0.32,
        teal=0.25,
        warm=0.95,
        grain=0.6,
        mid=0.55,
        halation=0.3,
        tk=0.08,
    ),
    "flash": dict(
        ev=-0.55,
        sat=1.02,
        s=0.7,
        teal=0.45,
        warm=0.6,
        grain=0.45,
        mid=0.15,
        halation=0.7,
        tk=-0.04,
    ),
}


MONO = ("mono", "hardmono", "softmono", "hicontrast")
LABELS = {
    "standard": "Standard", "vivid": "Vivid", "softmono": "Soft Monotone",
    "hicontrast": "Hi-Contrast B&W", "hdrtone": "HDR Tone",
    "cinema_yellow": "Cinema (Yellow)", "cinema_green": "Cinema (Green)",
}
RECIPES.update(
    standard=dict(ev=0, sat=1, s=0, teal=0, warm=0, grain=0),
    vivid=dict(ev=-.12, sat=1.28, s=.53, teal=.12, warm=.18, grain=0),
    softmono=dict(ev=0, sat=0, s=.08, teal=0, warm=0, grain=0),
    hicontrast=dict(ev=-.15, sat=0, s=1, teal=0, warm=0, grain=.52),
    hdrtone=dict(ev=0, sat=1.04, s=.18, teal=0, warm=0, grain=0),
    cinema_yellow=dict(ev=-.36, sat=.92, s=.46, teal=.21, warm=.53,
                       grain=.22, wb_a=.043, wb_m=-.016),
    cinema_green=dict(ev=-.42, sat=.87, s=.5, teal=.48, warm=.08,
                      grain=.22, wb_a=-.022, wb_m=-.037),
)

# Original sRGB interpretations. Keep the first 21 recipes in their original order.
BRANDS = {
    # display, Chinese, EV, saturation, contrast, teal, warm, grain, toe, shoulder, amber, magenta
    "gr_snap": ("GR Snap", "日街快拍", -.34, 1.08, .63, .24, .26, .24, .10, -.08, .008, .00),
    "gr_mist": ("GR Mist", "柔光负片", .10, .78, .16, .12, .34, .18, -.16, -.18, .018, .01),
    "gr_night": ("GR Night", "夜街正片", -.08, 1.06, .38, .46, .32, .24, -.14, -.19, -.01, .01),
    "sony_fl": ("Sony FL", "晴空胶片", -.23, .83, .69, .28, .09, .08, .09, -.03, -.014, -.014),
    "sony_in": ("Sony IN", "哑光", .04, .71, .11, .16, .12, .06, -.20, -.12, -.008, .01),
    "sony_sh": ("Sony SH", "柔亮高调", .48, .84, .09, .06, .07, .02, -.12, -.20, .006, .014),
    "sony_vv2": ("Sony VV2", "澄澈鲜彩", .14, 1.21, .25, .11, .08, 0, -.05, -.09, -.008, .008),
    "canon_portrait": ("EOS Portrait", "暖肤", .16, .98, .23, .03, .16, .02, -.09, -.13, .016, .01),
    "canon_detail": ("EOS Detail", "精细纹理", -.04, .96, .46, .02, .03, 0, .07, .04, 0, 0),
    "canon_land": ("EOS Landscape", "蓝绿风光", -.13, 1.12, .57, .16, .07, 0, .06, -.08, -.009, -.008),
    "fuji_chrome": ("Classic Chrome", "经典纪实", -.28, .73, .56, .31, .23, .21, .14, -.13, .006, -.006),
    "fuji_velvia": ("Velvia", "浓彩山野", -.19, 1.20, .67, .15, .20, .08, .11, -.06, .004, .014),
    "fuji_eterna": ("Eterna", "电影柔影", -.12, .64, .18, .31, .24, .17, -.18, -.17, -.006, -.006),
    "fuji_reala": ("Reala Ace", "自然硬调", -.07, 1.01, .61, .05, .06, .06, .08, -.03, .002, .003),
}
for _key, (_label, _zh, *_params) in BRANDS.items():
    LABELS[_key] = _label
    RECIPES[_key] = dict(zip("ev sat s teal warm grain lo hi wb_a wb_m".split(), _params, strict=True))

for _name, _recipe in RECIPES.items():
    _recipe["cluster"] = .30 if _name == "portrait" else .36
    _recipe["tail"] = 0 if _name in MONO else .10


RECIPES["print400"] = dict(ev=-.09, sat=.91, s=.41, teal=.43, warm=.53,
    grain=.48, mid=.19, halation=.23, tk=.015, lo=-.12, hi=-.17,
    wb_a=.006, wb_m=.003, cluster=.53, tail=.07)

LEGACY = {k: RECIPES[k].copy() for k in ("positive", "negative", "bleach")}
RECIPES["positive"].update(lo=.14, hi=-.10, hue=-.035, wb_a=.012, wb_m=.004,
                           teal=.65, warm=.65)
RECIPES["negative"].update(lo=-.09, hi=-.06, hue=.026, wb_a=.009, wb_m=.003,
                           warm=.67, mid=.32)
RECIPES["bleach"].update(lo=.05, hi=.13, hue=-.018, wb_a=-.006, wb_m=.002,
                         s=.78, teal=.22, warm=.28, halation=.28)


def grain_field(width, start, stop, seed, cluster):
    """Unit variance, independent rows of random knots in absolute coordinates."""
    def layer(step):
        def knots(row):
            rng = np.random.default_rng([seed, step, int(row)])
            return rng.standard_normal((width-1)//step+2, dtype=np.float32)

        def blend(a, b, t):
            return (a*(1-t)+b*t) / np.sqrt((1-t)**2+t**2)

        if step == 1:
            return np.stack([knots(y)[:width] for y in range(start, stop)])
        x = np.arange(width)
        i, dx = x//step, (x%step).astype(np.float32)/step
        rows = []
        for j in range(start//step, (stop-1)//step+2):
            v = knots(j)
            rows.append(blend(v[i], v[i+1], dx))
        grid = np.stack(rows)
        y = np.arange(start, stop)
        j = y//step-start//step
        return blend(grid[j], grid[j+1], (y%step).astype(np.float32)[:,None]/step)

    fine = layer(1)
    if not cluster:
        return fine
    return (np.float32((1-cluster**2)**.5)*fine
            + cluster*(.8*layer(3)+.6*layer(7)))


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


try:
    SRGB = (
        ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")) if ImageCms else None
    )
except (ImportError, OSError):
    # Pillow may defer a native import failure until the first profile call.
    SRGB = None
SRGB_BYTES = SRGB.tobytes() if SRGB else None


def working_rgb(raw, parser):
    budget(raw.size)
    if not SRGB:
        parser.error("LittleCMS required for sRGB")
    if raw.mode.startswith("I") or raw.mode == "F":
        parser.error(
            "high depth grey requires explicit full-range conversion to 8-bit sRGB"
        )
    if raw.mode != "LAB" and (
        "A" in raw.getbands()
        or "a" in raw.getbands()
        or "transparency" in raw.info
        or raw.mode == "P"
    ):
        if raw.convert("RGBA").getchannel("A").getextrema() != (255, 255):
            parser.error("transparent pixels are unsupported")
    photo = ImageOps.exif_transpose(raw)
    budget(photo.size)
    profile = raw.info.get("icc_profile")
    if profile is None and "icc_profile" not in raw.info:
        rgb = photo.convert("RGB")
        rgb.info.clear()
        return rgb
    if not profile:
        parser.error("invalid empty ICC profile")
    try:
        src = ImageCms.ImageCmsProfile(io.BytesIO(profile))
        if photo.mode in ("P", "RGBA", "RGBX"):
            photo = photo.convert("RGB")
        rgb = ImageCms.profileToProfile(photo, src, SRGB, outputMode="RGB")
        rgb.info.clear()
        return rgb
    except (ImageCms.PyCMSError, OSError, ValueError) as exc:
        parser.error(f"cannot convert embedded ICC to sRGB: {exc}")


def recipe_table():
    keys = "ev sat s teal warm grain mid halation tk lo hi hue wb_a wb_m cluster tail".split()
    rows = [["recipe", *keys], ["---"] * (1 + len(keys))]
    for name, params in RECIPES.items():
        rows.append([name, *(f"{params.get(k, 0):.3f}" for k in keys)])
    return "\n".join("| " + " | ".join(row) + " |" for row in rows)


def focus_offset(distance, fraction):
    value = distance * fraction
    return math.floor(math.nextafter(value, math.inf))


def edge_samples(ref, left, right, step):
    # Count by row, then map uniformly spaced ranks to columns in selected rows.
    h = len(ref)
    col = slice(left, right, step)
    prev = slice(left-1, right-1, step)
    def edges(y, end):
        mid = ref[y:end, col]
        dx = abs(ref[y:end, left+1:right+1:step] - ref[y:end, prev])
        dy = abs(ref[y+1:end+1, col] - ref[y-1:end-1, col])
        sx = abs(mid - ref[y:end, prev])
        sy = abs(mid - ref[y-1:end-1, col])
        return ((dx+dy >= 12) | (sx >= 12) | (sy >= 12),
                max(dx.max(), sx.max()) >= 12, max(dy.max(), sy.max()) >= 12)

    counts = np.zeros(h, dtype=np.int64)
    rx = ry = False
    for y in range(1, h-1, 128):
        end = min(y+128, h-1)
        mask, horizontal, vertical = edges(y, end)
        counts[y:end] = np.count_nonzero(mask, axis=1)
        rx |= horizontal
        ry |= vertical
    stops = counts.cumsum()
    total = stops[-1]
    if total < 16:
        return None, rx, ry
    ranks = np.linspace(0, total-1, min(2048, total), dtype=int)
    rows = stops.searchsorted(ranks, side="right")
    cols = np.empty_like(rows)
    for y in range(1, h-1, 128):
        end = min(y+128, h-1)
        lo, hi = rows.searchsorted([y, end])
        if hi > lo:
            mask = edges(y, end)[0]
            indices = np.flatnonzero(mask)[ranks[lo:hi] - stops[y-1]]
            cols[lo:hi] = left + (indices % mask.shape[1]) * step
    return (rows, cols), rx, ry


def check_alignment(ref, patch, parser, vertical=False):
    if vertical:
        ref, patch = ref.T, patch.T
    if np.array_equal(ref, patch):
        print("alignment_mae=0.000 identical channel")
        if np.ptp(ref) < 12:
            print("manual review: low texture", file=sys.stderr)
        return
    error = np.abs(ref - patch).mean()
    print(f"alignment_mae={error:.3f}")
    if error > 18:
        parser.error("generated centre differs too much; manual review: align before merge")
    h, w = ref.shape
    band = min(32, w)
    # Sample edges in each region separately so blank sky cannot dilute a shift.
    regions = [("global", 0, w), ("left", 0, band), ("right", w - band, w)]
    print(
        "manual review: check scale, repeating texture and shifts beyond ±16",
        file=sys.stderr,
    )
    if w >= 96:
        regions.extend(
            (f"block-{i}", i * w // 4, (i + 1) * w // 4) for i in range(4)
        )
    if w > 32:
        regions.extend([("left-inner", 0, 8), ("right-inner", w - 8, w)])
    for label, lo, hi in regions:
        if vertical:
            label = label.replace("left", "top").replace("right", "bottom")
        ry, rx = min(16, h // 5), min(16, w // 5)
        left, right = max(lo, 1), min(hi, w - 1)
        top = 1
        if right <= left or h <= 2 * top:
            print(f"alignment={label} manual review: small region", file=sys.stderr)
            continue
        step = max(1, (right - left) // 1024)
        samples, rx_ok, ry_ok = edge_samples(ref, left, right, step)
        if not rx_ok:
            rx = 0
        if not ry_ok:
            ry = 0
        if samples is None:
            print(f"alignment={label} manual review: low texture", file=sys.stderr)
            continue
        y, x = samples
        centre = ref[y, x]

        original_error = abs(centre - patch[y, x])
        baseline = original_error.mean()

        def score(dy, dx):
            # Keep out-of-bounds samples at baseline, never reward dropping edges.
            yy, xx = y + dy, x + dx
            valid = (yy >= 0) & (yy < h) & (xx >= 0) & (xx < w)
            if valid.all():
                return abs(centre - patch[yy, xx]).mean()
            residual = original_error.copy()
            residual[valid] = abs(centre[valid] - patch[yy[valid], xx[valid]])
            return residual.mean()

        if baseline < 3:
            continue
        best = (baseline, 0, 0)
        for stride in (4, 2, 1):
            _, cy, cx = best
            radius = 16 if stride == 4 else 2 * stride
            for dy in range(max(-ry, cy - radius), min(ry, cy + radius) + 1, stride):
                for dx in range(
                    max(-rx, cx - radius), min(rx, cx + radius) + 1, stride
                ):
                    value = score(dy, dx)
                    if (value, abs(dy) + abs(dx)) < (
                        best[0],
                        abs(best[1]) + abs(best[2]),
                    ):
                        best = value, dy, dx
        if best[0] > baseline * 0.5:
            # A thin line may lie entirely between coarse samples.
            for dy in range(-ry, ry + 1):
                for dx in range(-rx, rx + 1):
                    value = score(dy, dx)
                    if (value, abs(dy) + abs(dx)) < (
                        best[0],
                        abs(best[1]) + abs(best[2]),
                    ):
                        best = value, dy, dx
        value, dy, dx = best
        if score(dy, 0) == value:
            dx = 0
        if score(0, dx) == value:
            dy = 0
        if vertical:
            dy, dx = dx, dy
        if value + 1 < baseline * 0.7:
            parser.error(
                f"shifted {label} dy={dy} dx={dx} edge_mae={baseline:.2f}->{value:.2f}"
            )
        if baseline > 12:
            print(
                f"alignment={label} manual review: uncertain structure", file=sys.stderr
            )


def seam_displacement(a, b, *, evidence=False):
    # Keep channel differences before averaging to catch equal-mean colours.
    if len(a) < 64 or a.shape[1] < 3:
        return (0, 0.0, "none", False) if evidence else (0, 0.0)
    left, right = a[:, -1], b[:, 0]
    # No translation can be established against a constant reference.
    if not np.ptp(left, axis=0).any() or not np.ptp(right, axis=0).any():
        return (0, 0.0, "flat", False) if evidence else (0, 0.0)
    errors = []
    for i in range(-8, 9):
        delta = left[8:-8] - right[8+i:len(a)-8+i]
        absolute = abs(delta)
        errors.append((abs(delta.mean(1)).mean(), absolute.mean(),
                       np.minimum(absolute, 12).mean()))
    candidates = []
    for mode, curve in zip(("mean", "rgb", "capped"), np.asarray(errors).T):
        best = curve.argmin()
        gain = float(curve[7:10].min() / max(1, curve[best]))
        offset = int(best - 8) if gain > 1 else 0
        # At the search boundary a sloping edge may still be improving.
        severe = abs(offset) >= 4 and (gain >= 1.3 if mode == "capped"
                                     else gain >= 1.6 and abs(offset) < 8)
        candidates.append((severe, gain, offset, mode))
    severe, gain, offset, mode = max(candidates)
    if not severe:
        from inspection import relative_displacement
        motion=relative_displacement(a,b)
        if motion is not None:
            offset,gain=motion
            mode,severe="local",True
    return (offset, gain, mode, severe) if evidence else (offset, gain)


def seam_run(a, b):
    # Look for a jump followed by a return within three columns.
    n = a.shape[1]
    if n < 2:
        return 0
    jump = abs(a[:, -1] - b[:, 0]).mean(1)
    local = np.concatenate([abs(np.diff(z, axis=1)).mean(2) for z in (a, b)], axis=1)
    unusual = jump > np.maximum(36, 4 * np.median(local, axis=1))
    returns = np.zeros(len(a), dtype=bool)
    for i in range(1, min(n, 4)):
        for outer, inner in ((a[:, -1 - i], b[:, 0]), (b[:, i], a[:, -1])):
            returns |= abs(outer - inner).mean(1) < jump * 0.35
    edges = np.flatnonzero(np.diff(np.r_[False, unusual & returns, False]))
    return int(np.max(edges[1::2] - edges[::2], initial=0))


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


EFFECT_ROWS = 256


# Base, foliage, blue/cyan, red/magenta. Additions act on graded chroma.
RICH = {
    "gr_snap": (.11,.04,.03,.09), "gr_mist": (.07,.02,.03,.03),
    "gr_night": (.10,.02,.08,.06), "sony_fl": (.10,.09,.08,.01),
    "sony_in": (.07,.03,.04,.02), "sony_sh": (.08,.02,.04,.04),
    "sony_vv2": (.09,.03,.04,.05), "canon_portrait": (.06,.02,.02,.04),
    "canon_detail": (.10,.04,.04,.02), "canon_land": (.10,.08,.09,.02),
    "fuji_chrome": (.09,.03,.07,.05), "fuji_velvia": (.09,.08,.05,.06),
    "fuji_eterna": (.07,.02,.05,.02), "fuji_reala": (.10,.05,.03,.04),
}


# Spatial finish only. Keep static LUT nodes and default renders unchanged.
# Shadow retention, highlight compression, texture, grain cluster, blur / short edge.
FINISH = {
    "gr":    (.68, .32, .12, .44, .005),
    "fuji":  (.60, .46, .06, .51, .010),
    "canon": (.54, .52, .09, .27, .016),
    "sony":  (.72, .40, .15, .24, .012),
}


# F+ accent density, foliage hue, blue hue, recovery of original skin chroma.
# The last step removes the luma component before mapping into display gamut.
COLOUR_FINISH = {
    "gr_snap":        (.14, .030, .019, .24),
    "gr_mist":        (.06, .013, .010, .32),
    "gr_night":       (.10, .012, .024, .35),
    "canon_portrait": (.04, .008, .006, .55),
    "canon_detail":   (.06, .009, .009, .40),
    "canon_land":     (.08,-.017, .014, .35),
    "fuji_chrome":    (.10, .032, .030, .26),
    "fuji_velvia":    (.06, .019,-.017, .30),
    "fuji_eterna":    (.05, .014, .019, .28),
    "fuji_reala":     (.08, .011, .010, .40),
    "sony_fl":        (.06,-.021, .024, .32),
    "sony_in":        (.05,-.009, .010, .30),
    "sony_sh":        (.04,-.006, .009, .44),
    "sony_vv2":       (.09,-.014, .014, .37),
}


def defocus(photo, mask, radius):
    """Normalized background convolution avoids bleeding faces into scenery."""
    if mask.size != photo.size or mask.mode != "L":
        raise ValueError("focus mask must be L and match content dimensions")
    kernel = ImageFilter.GaussianBlur(radius)
    bg = ImageOps.invert(mask)
    support = np.asarray(bg.filter(kernel))
    # Avoid amplifying rounding noise where the kernel sees almost no background.
    mix = np.minimum(np.asarray(bg), np.clip((support.astype(int)-48)*3,0,255))
    blurred = []
    for band in photo.split():
        weighted = Image.fromarray(np.rint(np.asarray(band,dtype=np.float32)*np.asarray(bg)/255).astype('uint8'))
        mean = np.asarray(weighted.filter(kernel),dtype=np.float32)*255/np.maximum(support,1)
        blurred.append(Image.fromarray(np.rint(np.minimum(mean,255)).astype('uint8')))
    return Image.composite(Image.merge("RGB",blurred),photo,Image.fromarray(mix.astype('uint8')))


# Only the 36 global transforms in RECIPES can be baked to .cube files.
PHOTO_RECIPES = (*RECIPES, "selective")
LABELS["selective"] = "Selective Color"


def grade(
    im,
    recipe,
    strength=1.0,
    grain_scale=1.0,
    seed=7,
    vignette=1.0,
    spatial=True,
    hdf=0.0,
    drc=0.0,
    clarity=0.0,
    masks=None, legacy=False, original_gamut=False, *, rich=False, _lut=False, finish=False, focus_mask=None, depth_map=None, subject_mask=None, subject_original=False, subject_style="natural",
):
    if recipe == "selective":
        if not spatial or _lut:
            raise ValueError("selective requires a spatial mask, no static LUT")
        return subject_colour.render(im,subject_mask,original=subject_original,style=subject_style)
    if rich and (legacy or original_gamut):
        raise ValueError("rich requires current gamut and recipes")
    if depth_map is not None and focus_mask is not None:
        raise ValueError("choose one optical mask")
    if (finish or depth_map is not None or focus_mask is not None) and (not spatial or legacy or original_gamut):
        raise ValueError("finish and focus mask require current spatial rendering")
    family = recipe.split("_")[0]
    lift_ratio, shoulder, texture, cluster, blur_ratio = FINISH.get(family, FINISH["gr"])
    protect = finish and recipe not in ("standard", "hicontrast")
    finish = finish and recipe in BRANDS
    r = LEGACY.get(recipe, RECIPES[recipe]) if legacy else RECIPES[recipe]
    if _lut and spatial:
        raise ValueError("LUT sampling requires spatial=False")
    w, h = im.shape[1::-1] if _lut else im.size
    src = np.asarray(im)
    cache = {} if masks is None else masks

    def shared(key, make):
        if key not in cache:
            cache[key] = np.asarray(make())
            cache[key].setflags(write=False)
        return cache[key]

    if spatial:
        light = shared("light", lambda: im.convert("L"))

        def blur(threshold, radius):
            return Image.fromarray(np.maximum(light, threshold) - threshold).filter(
                ImageFilter.GaussianBlur(radius)
            )

        if finish or recipe == "canon_detail":
            fine = shared("fine", lambda: im.convert("L").filter(ImageFilter.GaussianBlur(.85)))
        if recipe == "gr_night":
            smooth_rgb = shared("night_rgb", lambda: im.filter(ImageFilter.GaussianBlur(1)))
        if recipe == "hdrtone":
            local = shared("local", lambda: im.convert("L").filter(
                ImageFilter.GaussianBlur(max(3, min(w, h)/45))))
        if recipe not in MONO and recipe not in LABELS:
            halo = shared("halo", lambda: blur(180, max(2, w / 180)))
            tail = shared("tail", lambda: blur(205, max(9, w / 36)))
            halation = shared("halation", lambda: blur(205, max(3, w / 110)))
    dark = np.clip((110 - np.median(light[::8, ::8])) / 85, 0, 1) if spatial else 0.0
    rng = np.random.default_rng([seed, 0])
    result = np.empty_like(src)
    x2 = np.linspace(-1, 1, w, dtype=np.float32) ** 2
    y2 = np.linspace(-1, 1, h, dtype=np.float32) ** 2
    unit = lambda z: np.clip(z, 0, 1)
    dusk = recipe in ("bluehour", "golden")
    if spatial and (dusk or recipe == "positive"):
        guide = shared(
            "guide", lambda: im.filter(ImageFilter.GaussianBlur(max(2, w / 160)))
        )
        height = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    for start in range(0, h, 192):
        rows = slice(start, start + 192)
        a = src[rows].astype(np.float32) / 255
        red, green, blue = a.transpose(2, 0, 1)
        l = 0.213 * red + 0.715 * green + 0.072 * blue
        skin = (
            unit((red - green) * 14)
            * unit((green - blue) * 20)
            * unit((0.42 - red + green) * 8)
        )
        # Shadowed skin has small absolute RGB differences.
        skin = np.maximum(
            skin,
            unit((red - green + 0.004) * 56)
            * unit((red - blue) * 31)
            * unit((0.34 - l) * 8)
            * unit((0.22 - red + green) * 10),
        )
        olive = unit((green - blue) * 10) * unit((green - red + 0.045) * 10)
        cool = unit((blue - red) * 7) * unit((blue - green + 0.04) * 9)
        accent = unit((red - np.maximum(green, blue)) * 6)
        neutral = unit(1 - (a.max(2) - a.min(2)) / 0.18)
        white = neutral * unit((l - 0.61) / 0.26)
        if recipe == "alpine":
            olive *= 0.34
            cool *= 0.58
        # Preserve shadow steps on already dark inputs and reserve white headroom.
        depth = (1 - 0.68 * dark) * (1 - 0.72 * skin)
        tone = l * (1 + (2 ** (r["ev"] / 2.2) - 1) * depth * (1 - l * l))
        # Sigmoid tone mapping (darktable filmic/sigmoid inspired): compress
        # luminance only, hue preserved by chroma scaling below; soft toe/shoulder.
        sig = 1 / (1 + np.exp(-(l - 0.52) * (2.2 + 3.4 * r["s"])))
        sig = (sig - 1 / (1 + np.exp(0.52 * (2.2 + 3.4 * r["s"])))) / (
            1 / (1 + np.exp(-0.48 * (2.2 + 3.4 * r["s"])))
            - 1 / (1 + np.exp(0.52 * (2.2 + 3.4 * r["s"])))
        )
        tone += depth * (
            0.45 * r["s"] * l * (1 - l) * (l - 0.52)
            + 0.55 * (np.clip(sig, 0, 1) - l) * r["s"]
        )
        tone *= 1 - 0.13 * olive - 0.07 * cool
        tone = np.clip(tone + r.get("tk", 0) * (1 - np.abs(l - 0.5) * 2), 0, 1)
        sat = r["sat"] + 0.35 * accent + 0.32 * cool - 0.46 * olive
        sat += (1 - sat) * skin * 0.88
        if recipe in MONO:
            sat = sat * 0
        shadow = (
            unit((0.63 - l) / 0.42) * unit(l / 0.16) * r["teal"] * (1 - 0.92 * skin)
        )
        gold = (
            unit((l - 0.27) / 0.46)
            * unit((1 - l) / 0.21)
            * r["warm"]
            * (1 - 0.73 * skin)
            * (1 - 0.88 * cool)
        )
        gold *= 1 - 0.85 * white
        if recipe == "alpine":
            tone += 0.54 * white * (l - tone)
            shadow *= 1 - 0.65 * neutral
        elif recipe == "window":
            # Keep the surround dense while easing compression in the view.
            view = unit((l - 0.18) / 0.44)
            tone += 0.68 * view * (l - tone)
            shadow *= view
            sat += 0.6 * (1 - sat) * neutral
        elif recipe == "negative":
            shadow *= 1 - 0.65 * neutral
            gold *= 1 - 0.65 * neutral
            # Negative-film hue base (not just desaturation): reds retreat
            # from solid-bright to faded vermilion (darker, less blue/purple,
            # a touch of orange), greens turn from yellow toward blue.
            # Skin is excluded so faces keep their colour.
            neg_red = accent * (1 - skin)
            # Only genuinely green, reasonably saturated pixels turn blue;
            # pale cream/yellow walls must not go cyan.
            neg_green = (
                olive
                * (1 - skin)
                * unit((green - np.maximum(red, blue)) * 9)
                * unit(((a.max(2) - a.min(2)) - 0.06) * 7)
            )
            tone *= 1 - (0.09 if legacy else .045) * neg_red
            sat -= (0.22 if legacy else .11) * neg_red + 0.05 * neg_green
        elif recipe == "neon":
            sat += 0.65 * (1 - sat) * unit((a.max(2) - 0.72) / 0.26)
        elif recipe == "portrait":
            tone += 0.34 * skin * (l - tone)
        # Neutral black fabric and lettering have little headroom for teal.
        if recipe != "bleach" or not legacy:
            detail = unit((0.23 - l) / 0.17)
            shadow *= 1 - 0.72 * detail
            tone += 0.42 * detail * np.maximum(l - tone, 0)
        if recipe == "bleach":
            # Preserve lit cloud edges, including the original cool side.
            pale = unit((l - 0.32) / 0.2) * unit((red - blue + 0.12) / 0.12)
            shadow *= 1 - pale
            gold *= 1 - 0.8 * cool
        if spatial and recipe == "positive":
            rr, gg, bb = (guide[rows].astype(np.float32) / 255).transpose(2, 0, 1)
            daylight = (
                unit((0.70 - height[rows]) / 0.6)
                * unit((bb - gg) / 0.12)
                * unit((gg - rr) / 0.12)
                * cool
                * unit((l - 0.19) / 0.16)
            )
            tone *= 1 - 0.09 * daylight
            shadow *= 1 - 0.85 * daylight
            gold *= 1 - daylight
        if spatial and dusk:
            y = height[rows]
            # Include muted cyan skies, fading out before peach clouds.
            upper = unit((0.57 - y) / 0.48)
            rr, gg, bb = (guide[rows].astype(np.float32) / 255).transpose(2, 0, 1)
            sky = (
                upper
                * unit((bb - rr + 0.12) / 0.12)
                * unit((bb - gg + 0.135) / 0.09)
                * unit((gg - rr + 0.025) / 0.048)
                * unit((l - 0.18) / 0.18)
                * unit((0.96 - l) / 0.2)
                * (1 - skin)
            )
            sky *= 0.78 if recipe == "bluehour" else 0.25
            warm = unit((red - blue) * 12) * unit((green - blue) * 20)
            sunset = warm * unit((0.8 - y) / 0.18) * unit((l - 0.45) / 0.23)
            sat += 0.14 * sunset * (1 - 0.88 * skin)
            # Keep reflected amber on pavement and taper teal on neutral asphalt.
            road = unit((y - 0.64) / 0.19) * unit((red - blue + 0.045) / 0.065)
            shadow *= (1 - warm) * (1 - 0.78 * road) * (1 - sky)
            gold *= 1 - sky
            tone *= 1 - 0.13 * sky
        if "lo" in r:
            # Separate contrast pivots at quarter and three-quarter grey.
            u = np.where(l < .5, l, l - .5)
            zone = np.where(l < .5, r["lo"], r["hi"])
            tone = unit(tone + zone * (u - .25) * (16*u*(.5-u)) * (1-.8*skin))
        if recipe in LABELS and recipe not in MONO:
            sat = r["sat"] + (1-r["sat"]) * skin * .85
        if recipe in BRANDS:
            nature = np.maximum(olive, cool)
            if recipe in ("sony_fl", "canon_land", "fuji_velvia"):
                boost = .29 if recipe == "sony_fl" else .12
                sat += boost * nature * (1-skin)
            if recipe in ("fuji_velvia", "fuji_chrome"):
                # Optional in-camera Color Chrome FX Blue inspired density.
                blue_depth = cool * unit((blue-green-.04)*6) * (1-skin)
                tone *= 1 - (.075 if recipe == "fuji_velvia" else .045)*blue_depth
            if spatial and recipe == "canon_detail":
                residual = light[rows].astype(np.float32) - fine[rows]
                # Reject weak noise and strong edges prone to halos.
                gate = unit((np.abs(residual)-2)/4)*unit((32-np.abs(residual))/18)
                tone = unit(tone + .22*residual*gate*(1-.9*skin)/255)
            if recipe in ("sony_in", "gr_mist", "fuji_eterna"):
                tone = .035 + .93*tone
            if finish:
                # Preserve the black point and avoid piling contrast on skin.
                if recipe in ("gr_mist","fuji_eterna","sony_in"):
                    # Reopen midtones without lowering the raised black point.
                    tone += .05*(tone-.48)*4*tone*(1-tone)*(1-.7*skin)
                residual = light[rows].astype(np.float32)-fine[rows]
                band = unit((np.abs(residual)-3)/4)*unit((29-np.abs(residual))/15)
                if recipe not in ("canon_detail","gr_mist","gr_night","fuji_eterna","sony_in"):
                    tone = unit(tone + texture*band*residual*(1-skin)/255)
            if recipe == "canon_portrait":
                tone = unit(tone + .15*skin*l*(1-l))
            if recipe in ("canon_detail", "fuji_reala", "canon_land"):
                tone = unit(tone / (1-.10*olive-.05*cool))
        if protect:
            floor = l * lift_ratio * unit((.33-l)/.16)
            tone += np.maximum(floor-tone, 0)
            bright = np.maximum(tone-.72,0)
            tone -= shoulder * bright**2
            # Reintroduce source slope into already clipped shoulders.
            tone += unit((bright-.16)/.12) * .12 * (l-tone)
        if recipe == "softmono":
            tone = .06 + .88*l
        elif recipe == "hicontrast":
            tone = unit((l - .5)*1.68 + .48)
        elif recipe == "hdrtone":
            tone = l + .75*l*(1-l)*(.5-l)
            if spatial:
                detail = (light[rows].astype(np.float32)-local[rows])/255
                tone = unit(tone + .085*np.tanh(detail*9)*(1-.75*skin))
        if spatial and drc and recipe in BRANDS and not legacy:
            # Protect source separation before gamut mapping and quantization.
            floor = .90*l*unit((.32-l)/.18)
            tone += drc*np.maximum(floor-tone, 0)
        chroma = (a - l[..., None]) * sat[..., None]

        if spatial and recipe == "gr_night":
            diff = smooth_rgb[rows].astype(np.float32)/255 - a
            dy = diff @ np.array([.213,.715,.072], dtype=np.float32)
            weight = .46*unit((.40-l)/.24)*unit(1-np.abs(dy)*14)
            weight *= unit(1-np.max(np.abs(diff),axis=2)*6)*(1-skin)
            chroma += (diff-dy[...,None])*weight[...,None]

        def tint(mask, rgb):
            return mask[..., None] * np.asarray(rgb, dtype=np.float32)

        chroma += tint(shadow, (-0.092, 0.018, 0.088)) + tint(
            gold, (0.119, 0.038, -0.104)
        )
        mid_mask = (
            unit(1 - np.abs(l - 0.48) / 0.34) * (1 - 0.8 * skin) * (1 - 0.7 * cool)
        )
        if recipe not in MONO:
            chroma += tint(mid_mask * r.get("mid", 0), (0.052, 0.016, -0.046))
        if recipe == "negative":
            # Greens go blue-leaning instead of olive; reds shift vermilion.
            chroma += tint(olive * (1 - neg_green), (0.075, -0.012, -0.054))
            chroma += tint(neg_green, (-0.034, 0.008, 0.042))
            chroma += tint(neg_red, (-0.018, 0.038, -0.048))
            # Warm brown negative base (reference: stone street, faded warm
            # shadows, bright sky): shadows/mids lean brown, not teal-blue.
            # Cool glass/sky keeps some blue via the cool mask taper.
            brown = (
                unit((0.72 - l) / 0.55)
                * unit(l / 0.10)
                * (1 - 0.75 * cool)
                * (1 - 0.6 * skin)
            )
            chroma += tint(brown, (0.058, 0.026, -0.052))
        elif recipe == "cross":
            # Cross process: shadows go green-cyan, highlights yellow.
            chroma += tint(unit((0.6 - l) / 0.5), (-0.05, 0.075, 0.045))
            chroma += tint(unit((l - 0.55) / 0.4), (0.07, 0.045, -0.09))
            chroma += tint(olive, (-0.03, 0.05, 0.02))
        elif recipe == "print400":
            # Cool paper blacks and warm upper midtones, taper at paper white.
            tone = .019 + .958*tone
            chroma += tint(unit((.44-l)/.36)*(1-skin), (-.018,.009,.016))
            chroma += tint(4*l*(1-l)*l, (.032,.006,-.027))
        elif recipe == "retro":
            # Retro: faded warm wash, lifted milky shadows.
            chroma += tint(unit((0.75 - l) / 0.6), (0.045, 0.02, -0.04))
            chroma += tint(olive, (0.06, -0.01, -0.045))
        elif recipe in MONO or recipe in LABELS:
            pass  # true monochrome: no colour tints at all
        elif recipe == "flash":
            # Direct flash: foreground pops, edges fall to black (vignette
            # handled spatially); keep skin/white foreground clean.
            chroma += tint(olive, (0.075, -0.012, -0.054))
        else:
            chroma += tint(olive, (0.075, -0.012, -0.054))
        if spatial and dusk:
            chroma += tint(sky, (-0.16, -0.014, 0.145))
        if "wb_a" in r:
            # Approximate hue rotation around the grey axis, then two WB axes.
            if "hue" in r:
                turn = np.stack((blue-green, red-blue, green-red), axis=-1)
                chroma += turn * (r["hue"]*(1-skin))[..., None]
            amber, magenta = r["wb_a"], r["wb_m"]
            chroma += tint(4*l*(1-l)*(1-.8*skin), (amber, -magenta, -amber))
        if finish:
            red_gain, leaf_turn, blue_turn, skin_return = COLOUR_FINISH[recipe]
            value = unit((l-.07)/.21)*unit((.96-l)/.24)
            strength_map = value*(1-neutral)*(1-skin)
            original = a-l[...,None]
            delta = original * (red_gain*accent*strength_map)[...,None]
            delta += tint(leaf_turn*olive*strength_map, (1.,0.,-.65))
            delta += tint(blue_turn*cool*strength_map, (-.55,.44,0.))
            delta += (original-chroma)*(skin_return*skin*value)[...,None]
            delta -= (delta @ np.array([.213,.715,.072],dtype=np.float32))[...,None]
            # Protect saturated signs and fabrics from a second push by F+.
            span_in = np.ptp(a,axis=2)
            reserve = 1 - .85*unit((span_in-.46)/.35)
            chroma += delta*reserve[...,None]
            tone,chroma = develop(recipe,a,l,skin,tone,chroma)
        if recipe == "standard":
            tone, chroma = l, a-l[..., None]
        if rich and recipe not in MONO and recipe != "standard":
            span = a.max(2) - a.min(2)
            weight = unit((span-.04)/.12) * unit((.72-span)/.32)
            weight *= unit((l-.15)/.18) * unit((.90-l)/.18) * (1-skin)
            base_gain, leaf, sky_gain, red_gain = RICH.get(
                recipe, (.07 if r["sat"] < .85 else .12, .06, .04, .04))
            gain = base_gain + leaf*olive + sky_gain*cool + red_gain*accent
            # Expand along the existing tint, fading before the gamut knee.
            room = np.minimum(tone/np.maximum(.001,-chroma.min(2)),
                              (1-tone)/np.maximum(.001,chroma.max(2)))
            chroma *= (1 + weight*gain*unit((room-1.12)/.55))[...,None]
        # Scale all channels together at gamut boundaries to preserve hue.
        scale = np.minimum(
            1,
            np.minimum(
                tone / np.maximum(0.001, -chroma.min(2)),
                (1 - tone) / np.maximum(0.001, chroma.max(2)),
            ),
        )
        if not (original_gamut or legacy or recipe in MONO or recipe == "standard"):
            # Smooth the last fraction of available chroma along the same RGB ray.
            knee = .90 if r["sat"] >= 1 else .94
            usage = np.maximum(-chroma.min(2) / np.maximum(tone, 1e-6),
                               chroma.max(2) / np.maximum(1-tone, 1e-6))
            excess = np.maximum(usage-knee, 0)
            mapped = knee + (1-knee)*excess/(1-knee+excess)
            scale = np.minimum(scale, mapped / np.maximum(usage, 1e-6))
        color = tone[..., None] + chroma * scale[..., None]
        if spatial and recipe not in MONO and recipe not in LABELS:
            color += tint(halo[rows] / np.float32(75), (0.095, 0.069, 0.044)) * (
                1 - color
            )
            color += tint(
                (halation[rows] + np.float32(r["tail"])*(1-.5*hdf)*tail[rows]) / np.float32(50) * r.get("halation", 0) * 0.16,
                (0.30, 0.055, 0.012),
            ) * (1 - color)
        edge = ((x2 + y2[rows, None]) * 0.5) ** 2
        protection = np.maximum(skin, unit((0.32 - l) / 0.24))
        if recipe == "standard":
            color = a
        if spatial and recipe != "standard":
            color *= (
                1
                - (0.42 if recipe == "flash" else 0.21)
                * vignette
                * edge
                * (1 - 0.75 * protection)
            )[..., None]
        if protect:
            # A second floor after optical falloff only affects very deep shadows.
            # Fade by source intensity, with no pedestal on true black.
            guide_y = light[rows].astype(np.float32)/255
            target = guide_y * (1.12-.28*unit(guide_y/.08))
            current = color @ np.array([.299,.587,.114],dtype=np.float32)
            correction = np.maximum(0,target-current)*unit((.14-guide_y)/.08)
            color += correction[...,None]
        base = (
            np.repeat(l[..., None], 3, axis=2) if recipe in MONO else a
        )
        color = base + strength * (color - base)
        result[rows] = unit(color) if _lut else np.rint(unit(color) * 255).astype(np.uint8)
    if _lut:
        return result
    out = Image.fromarray(result)
    if spatial and (hdf or drc or clarity):
        # Keep the DRC float values until clarity has used its rounded guide.
        if drc:
            k = drc * min(1.0, ((light > 242).mean() + (light < 12).mean()) * 6 + 0.25)

        def adjusted(rows):
            arr = result[rows].astype(np.float32) / 255
            if drc:
                lift = 0.03 * k * (1 - arr) * np.clip((0.35 - arr) / 0.35, 0, 1) ** 2
                roll = 0.18 * k * arr * (1 - arr) * np.clip((arr - 0.6) / 0.4, 0, 1)
                arr = np.clip(arr + lift - roll, 0, 1)
            return arr

        def quantize(a):
            return np.rint(np.clip(a, 0, 1) * 255).astype(np.uint8)

        radius = max(3, w / 90)
        overlap = math.ceil(radius * 3) + 4 if clarity else 0
        processed = np.empty_like(result)
        for start in range(0, h, EFFECT_ROWS):
            end = min(start + EFFECT_ROWS, h)
            lo = max(0, start - overlap)
            core = slice(start - lo, end - lo)
            arr = adjusted(slice(lo, min(h, end + overlap)))
            if clarity:
                grey = Image.fromarray(quantize(arr)).convert("L")

                def channel(filt):
                    return np.asarray(grey.filter(filt))[core].astype(float)

                blur = channel(ImageFilter.GaussianBlur(radius))
                low = channel(ImageFilter.MinFilter(3))
                high = channel(ImageFilter.MaxFilter(3))
                y = np.asarray(grey)[core].astype(float)
                gain = clarity * 0.55 * np.clip(1 - (high - low) / 60, 0, 1)
                delta = np.clip((y - blur) * gain, low - y, high - y)
                processed[start:end] = quantize(
                    arr[core] + np.clip(delta, -5, 5)[..., None] / 255
                )
            else:
                processed[start:end] = quantize(arr)
        if hdf:
            light_out = np.asarray(Image.fromarray(processed).convert("L"))
            hl = Image.fromarray(np.maximum(light_out, 150) - 150)
            glow = np.asarray(hl.filter(ImageFilter.GaussianBlur(max(4, w / 60))))
            for start in range(0, h, 192):
                rows = slice(start, start + 192)
                arr = processed[rows].astype(np.float32) / 255
                mix = np.clip(glow[rows].astype(np.float32) / 105 * hdf * 0.55, 0, 1)
                processed[rows] = quantize(1 - (1 - arr) * (1 - mix[..., None]))
        out = Image.fromarray(processed)
    if depth_map is not None:
        from optics import aperture
        out = aperture(out,depth_map,min(w,h)*blur_ratio*1.15)
    if focus_mask is not None:
        out = defocus(out,focus_mask,max(.75,min(w,h)*blur_ratio))
    if spatial and grain_scale:
        # Apply grain once, in strips, after all optical effects.
        result = np.asarray(out).copy()
        for start in range(0, h, 192):
            rows = slice(start, start + 192)
            arr = result[rows].astype(np.float32) / 255
            lum = arr @ np.array([0.213, 0.715, 0.072], dtype=np.float32)
            amp = (
                0.023
                * r["grain"]
                * grain_scale
                * (0.30 + 2.1 * lum * (1 - lum) + 0.55 * (1 - lum) ** 2)
            )
            if protect:
                # Grain should not overwhelm the first few recorded shadow levels.
                amp *= .12 + .88*unit((lum-.018)/.085)
            arr += (grain_field(w, start, start+len(arr), seed, cluster if finish else r["cluster"]) * amp)[..., None]
            if recipe not in MONO:
                arr += (
                    rng.standard_normal(arr.shape).astype(np.float32)
                    * (amp * 0.14)[..., None]
                )
            result[rows] = np.rint(unit(arr) * 255).astype(np.uint8)
        out = Image.fromarray(result)
    return out


def letterbox(content, fmt, bar_scale=1.0):
    f = FORMATS[fmt]
    w, h = content.size
    if f["matte"]:
        # 2:1 canvas, border ~5.5% each side; content ratio already 2:1
        bw = round(w * 0.055 / 0.89)
        bh = round(h * 0.055 / 0.89)  # border = 5.5% of canvas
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


def preview_font():
    from PIL import ImageFont

    ZH = {
        "positive": "正片",
        "negative": "负片",
        "bleach": "漂白",
        "golden": "黄金时刻",
        "bluehour": "蓝调时刻",
        "neon": "霓虹夜景",
        "portrait": "人像",
        "alpine": "高山晴日",
        "window": "窗框式",
        "mono": "单色",
        "standard": "标准", "vivid": "鲜艳", "softmono": "柔和单色",
        "hicontrast": "高反差黑白", "hdrtone": "高动态影调",
        "cinema_yellow": "电影黄", "cinema_green": "电影绿",
        "hardmono": "硬黑白",
        "cross": "正负逆冲",
        "retro": "复古",
        "print400": "彩负印相",
        "selective": "主体保色",
        "flash": "闪光直打",
    }
    ZH.update({k: v[1] for k,v in BRANDS.items()})
    font = None
    paths = (
        os.getenv("VAN_CJK_FONT", "").split(os.pathsep)
        if os.getenv("VAN_CJK_FONT")
        else [
            str(Path(sys.prefix) / "fonts" / "NotoSansSC.ttf"),
            str(Path(sys.prefix) / "fonts" / "NotoSansCJK-Regular.ttc"),
            "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/System/Library/Fonts/PingFang.ttc",
            "C:/Windows/Fonts/msyh.ttc",
        ]
    )
    for path in paths:
        try:
            candidate = ImageFont.truetype(path, 17)
            missing = bytes(candidate.getmask(chr(0xFFFF)))
            if all(
                bytes(candidate.getmask(ch)) != missing
                for ch in set("".join(ZH.values()))
            ):
                font = candidate
                break
        except (OSError, ValueError):
            continue
    if font is None:
        print(
            "WARNING font: " + " ".join(f"{k}={v}" for k, v in ZH.items()),
            file=sys.stderr,
        )
    return font, ZH


def safe_rect(size):
    w, h = size
    return round(.05*w), round(.10*h), w-round(.05*w), h-round(.08*h)


def tone_review(source, graded, name):
    """Report extra near-black or near-white area, excluding all padding."""
    def counts(image):
        hist = image.convert("L").histogram()
        return sum(hist[:5]), sum(hist[251:])
    before, after = counts(source), counts(graded)
    total = source.width * source.height
    review = False
    for label, old, new in zip(("shadow", "highlight"), before, after):
        if (new - old) * 20 >= total:
            review = True
            print(f"WARNING tone={label} recipe={name} before={old/total:.2%} "
                  f"after={new/total:.2%} manual review", file=sys.stderr)
    lum,channel = clipped_tiles(source,graded)
    if lum >= .08 or channel >= .18:
        review = True
        print(f"WARNING local_clip recipe={name} tone={lum:.2%} channel={channel:.2%}",file=sys.stderr)
    return review


def recommend(content, context, selection, subject_mask=None, auto_strength=False, **options):
    local = {}
    # An automatic spatial effect must not silently cancel requested optics.
    optics_requested = any(options.get(k) is not None for k in ("depth_map","focus_mask"))
    scores = rank(content,subject_mask=subject_mask,selection=None if optics_requested else selection,
                  evidence=local,quiet=True)
    if "mask" in selection and subject_mask is None:
        reason = subject_colour.review_auto(content,selection["mask"],local["faces"],
                                             options.get("subject_style","natural"))
        print("selective_trial="+reason,file=sys.stderr)
        if reason != "ok":
            del selection["mask"], scores["selective"]
    scene = local["scene"]
    if context is not None and "selective" not in scores:
        original = {}
        prior = rank(context,evidence=original,quiet=True)
        # Source anchors the story. A visible face in a close crop takes priority.
        if not local["faces"] or scene != "portrait":
            weight = .68 if scene != original["scene"] else .30
            combined = {k:weight*prior[k]+(1-weight)*v for k,v in scores.items()}
            scores = dict(sorted(combined.items(),key=lambda pair:-pair[1]))
            scene = original["scene"]
    scores = shortlist(content,scores,grade,options,local["faces"])
    key = next(iter(scores))
    if auto_strength and key!="selective":
        selection.update(tune(content,key,grade,options,local["faces"]))
    print(f"scene={scene} crop_scene={local['scene']} light={local['light']} detector={local['detector']} "
          "top3="+",".join(f"{k}:{scores[k]:.2f}" for k in list(scores)[:3]))
    return scores


def preview_sheet(
    im,
    ratio,
    focal_y,
    focal_x,
    strength=1.0,
    grain=1.0,
    vignette=1.0,
    hdf=0.0,
    drc=0.0,
    clarity=0.0,
    fit="crop",
    width=0,
    grid="thirds", auto_strength=False,
    rect=None, legacy=False, original_gamut=False, rich=False, finish=False, focus_mask=None, depth_map=None, subject_mask=None, subject_original=False, subject_style="natural",
):
    from PIL import ImageDraw

    font, ZH = preview_font()
    small, box = compose(im, ratio, fit, width, focal_y, focal_x, rect)
    thumb_w = 440
    thumb_h = round(thumb_w * box[1] / box[0])
    selection = {}
    scores = recommend(small,im if fit=="crop" and im.size!=small.size else None,
                       selection,subject_mask,auto_strength=auto_strength,subject_style=subject_style,strength=strength,grain_scale=grain,vignette=vignette,
                       rich=rich,finish=finish,legacy=legacy,original_gamut=original_gamut,
                       hdf=hdf,drc=drc,clarity=clarity,depth_map=depth_map, focus_mask=focus_mask)
    subject_mask = selection.get("mask",subject_mask)
    strength = selection.get("strength",strength)
    grain = selection.get("grain_scale",grain)
    ranked = []
    names = list(PHOTO_RECIPES if subject_mask is not None else RECIPES)
    cols = 6 if ratio < 1 else 2
    rows = (len(names) + cols - 1) // cols
    sheet = Image.new("RGB", budget((cols * thumb_w, rows * (thumb_h + 26))), (18, 18, 18))
    d = ImageDraw.Draw(sheet)
    masks = {}
    for i, name in enumerate(names):
        g = grade(
            small,
            name,
            finish=finish, depth_map=depth_map, focus_mask=focus_mask, subject_mask=subject_mask, subject_original=subject_original, subject_style=subject_style, masks=masks, legacy=legacy, original_gamut=original_gamut, rich=rich,
            strength=strength,
            grain_scale=grain,
            vignette=vignette,
            hdf=hdf,
            drc=drc,
            clarity=clarity,
        )
        if name == next(iter(scores)):
            tone_review(small, g, name)
        y8 = np.asarray(g.convert("L"))
        tone_score = (
            100
            - 70 * ((y8 < 5) | (y8 > 250)).mean()
            - abs(y8.mean() - 90) * 0.25
            - abs(y8.std() - 52) * 0.2
        )
        g = pad(g, box, 14 if ratio == 2 else 0).resize((thumb_w, thumb_h), Image.LANCZOS)
        # Contrast-weighted centroid distance to thirds intersections.
        active_w, active_h = (
            max(1, round(n * scale))
            for n, scale in zip(y8.shape[::-1], (thumb_w / box[0], thumb_h / box[1]))
        )
        intensity = np.asarray(
            Image.fromarray(y8).resize((active_w, active_h)), dtype=float
        )
        weights = abs(intensity - intensity.mean()) + 0.01
        cy, cx = [
            (np.average(axis, weights=weights) + 0.5 - n / 2) / extent + 0.5
            for axis, n, extent in zip(
                np.indices(weights.shape), weights.shape, (thumb_h, thumb_w)
            )
        ]
        comp = 100 * (
            1
            - min(
                1,
                2
                * math.hypot(
                    min(abs(cx - t) for t in (1 / 3, 2 / 3)),
                    min(abs(cy - t) for t in (1 / 3, 2 / 3)),
                ),
            )
        )
        score = scores[name]
        ranked.append((score, i))
        if grid != "none":
            g = Image.blend(g, composition_grid(g, grid), 0.45)
        if ratio < 1 and grid != "none":
            ImageDraw.Draw(g).rectangle(safe_rect(g.size), outline="#ffd36b", width=2)
        x = (i % cols) * thumb_w
        y = (i // cols) * (thumb_h + 26)
        sheet.paste(g, (x, y + 26))
        label = (LABELS.get(name, name) + " " + (ZH[name] if font else "")
                 + f" fit {score:.1f} tone {tone_score:.0f} comp {comp:.0f}")
        if rich and name not in MONO and name not in ("standard","selective"):
            label = "R+ " + label
        if finish and name not in ("standard", "hicontrast","selective"):
            label = "F+ " + label
        face = font
        while face and face.size > 9 and d.textlength(label, font=face) > 338:
            face = face.font_variant(size=face.size-1)
        d.text((x+8, y+1), label, fill=(240, 240, 240), font=face)
    if subject_mask is not None:
        # Fill the last comparison slot with the ungraded source.
        y = (rows-1)*(thumb_h+26)
        reference = pad(small,box,14 if ratio==2 else 0)
        sheet.paste(reference.resize((thumb_w,thumb_h),Image.LANCZOS),(thumb_w,y+26))
        d.text((thumb_w+8,y+1),"Original",font=font,fill="white")
    i = names.index(next(iter(scores)))
    score = scores[names[i]]
    d.text(
        ((i % cols) * thumb_w + 352, (i // cols) * (thumb_h + 26) + 1),
        "TOP 1",
        font=font,
        fill="gold",
    )
    print(f"recommended={names[i]} score={score:.2f} grid={grid}")
    sheet.info["recipes"] = len(names)
    return sheet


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


def verify(path, im, x, top=0):
    count = maximum = 0
    with Image.open(path) as saved:
        if saved.mode != "RGB" or "transparency" in saved.info:
            raise ValueError("expected opaque RGB without tRNS")
        for y in range(0, im.height, 128):
            end = min(y + 128, im.height)
            patch = saved.crop((x, top+y, x + im.width, top+end))
            ref = im.crop((0, y, im.width, end))
            diff = abs(np.asarray(patch, np.int16) - np.asarray(ref))
            count += np.any(diff, axis=2).sum()
            maximum = max(maximum, diff.max())
    print(f"changed_pixels={count} max_delta={maximum}")
    if count:
        raise ValueError("original region changed")


def wide_bands(canvas, k, space):
    # Adjacent same-side strips estimate the local trend away from feathering.
    for gap, width in ((12, 20), (30, 40)):
        span = gap + 2*width
        if space < span or canvas.height < 32:
            continue
        strips = [np.asarray(canvas.crop((k+x, 0, k+x+width, canvas.height)), np.float32)
                  for x in (-span, -gap-width, gap, gap+width)]
        colors = np.stack([a.mean(1) for a in strips], axis=1)
        gradients = np.stack([abs(np.diff(a, axis=0)).mean((1,2)) for a in strips], axis=1)
        start = stop = None
        for y in sorted(set(range(0, canvas.height-31, 16)) | {canvas.height-32}):
            outer, left, right, far = colors[y:y+32].mean(0)
            jump = left-right
            jump -= jump.mean()
            slopes = np.stack([outer-left, right-far])
            slopes -= slopes.mean(1, keepdims=True)
            trend = abs(slopes).max(0) * (2*gap+width) / width
            a,b,c,d = gradients[y:y+31].mean(0)
            if (np.any(abs(jump) > 9 + 1.25*trend)
                    or abs(b-c) > max(2.5, .36*max(b,c), 1.6*max(abs(a-b), abs(c-d)))):
                if start is not None and y > stop:
                    yield gap, start, stop
                    start = None
                if start is None:
                    start = y
                stop = y+32
        if start is not None:
            yield gap, start, stop


def flat_step(a, b):
    """Flag a coherent discontinuity above the local gradient on smooth strips."""
    if min(a.shape[1], b.shape[1]) < 4 or len(a) < 16:
        return False
    left, right = a[:, -4:].astype(float), b[:, :4].astype(float)
    slopes = np.concatenate([np.diff(z, axis=1) for z in (left, right)], axis=1)
    step = right[:, 0] - left[:, -1] - np.median(slopes, axis=1)
    quiet = np.abs(slopes).mean((1, 2)) < 1.6
    for sign in (-1, 1):
        for threshold, span, minimum in ((6,32,28),(14,16,16)):
            hits = (sign*step >= threshold) & quiet[:, None]
            counts = np.cumsum(np.pad(hits, ((1,0),(0,0))), axis=0)
            if np.any(counts[span:] - counts[:-span] >= minimum):
                return True
    return False


def seam_metrics(a, b):
    """Measure adjacent RGB bands in floating point for both axes."""
    residual = abs(a.mean(1) - b.mean(1)).mean(1)
    colour = residual.mean()

    def sharp(z):
        return sum(abs(np.diff(z, axis=i)).mean() for i in (0, 1) if z.shape[i] > 1)

    detail = abs(sharp(a) - sharp(b))
    run = seam_run(a, b)
    jump = np.median(abs(a[:, -1] - b[:, 0]).mean(1))
    offset, gain, method, shifted = seam_displacement(a, b, evidence=True)
    # An object several pixels away can dominate the broad strip while
    # the actual join is continuous. Require local evidence in that case.
    inner = abs(sharp(a[:,-4:])-sharp(b[:,:4]))
    adjacent = max(np.median(abs(np.diff(z,axis=1))) for z in (a[:,-4:],b[:,:4])) if a.shape[1]>1 else 0
    abrupt = detail > 14 and (inner > 8 or jump > max(6,1.6*adjacent) or run >= 8)
    severe = (run >= 40 or (colour > 24 and jump > 24) or abrupt
              or (detail > 12 and jump > 12)
              or shifted)
    return residual, colour, detail, run, jump, offset, gain, method, severe


def seams(canvas, x, w, vertical=False, *, native_verified=False):
    if vertical:
        canvas = canvas.transpose(Image.Transpose.TRANSPOSE)
    worst = "ok"
    axis = "x" if vertical else "y"
    spans = "cols" if vertical else "rows"
    for side, k, space in (("left", x, x), ("right", x + w, canvas.width - x - w)):
        if vertical:
            side = "top" if side == "left" else "bottom"
        n = min(16, w, space)
        if not n:
            continue
        import vision

        result = vision.lines(canvas, k, min(w, space))
        if result is None:
            print(f"lines={side} skipped", file=sys.stderr)
        else:
            total, gaps = result
            status = "WARNING" if gaps else ("OK" if total else "NO_EVIDENCE")
            print(
                f"{status} lines={side} segments={total} unmatched_{axis}={gaps}",
                file=sys.stderr,
            )
        warn = result is not None and bool(gaps)
        from inspection import boundary_flags
        flags=boundary_flags(canvas,k,min(w,space))
        if flags:
            warn=True
            print(f"WARNING environment={side} risks={','.join(flags)} manual review",file=sys.stderr)
        for gap, lo, hi in wide_bands(canvas, k, min(w, space)):
            warn = True
            print(f"WARNING wide_band={side} gap={gap} {spans}=[{lo},{hi}) manual review", file=sys.stderr)
        a, b = np.split(
            np.asarray(canvas.crop((k - n, 0, k + n, canvas.height)), dtype=float),
            2,
            axis=1,
        )
        residual, colour, detail, run, jump, offset, gain, method, severe = seam_metrics(a, b)
        # After strong decimation the 16-pixel band may span a different
        # object. Keep the alert, but require a discontinuity for rejection
        # when the original join passed at full scale.
        if (native_verified and severe and detail>14 and jump<=10 and run<8
                and abs(offset)<4 and n>=4):
            adjacent = max(np.median(abs(np.diff(z,axis=1))) for z in (a[:,-4:],b[:,:4]))
            if jump<=adjacent:
                print(f"WARNING scale_dependent_detail={side}",file=sys.stderr)
                severe=False
        if flat_step(a, b):
            warn = True
            print(f"WARNING flat_step={side} manual review", file=sys.stderr)
        if len(residual) >= 16:
            windows = np.lib.stride_tricks.sliding_window_view(residual, 16)
            persistent = np.percentile(windows, 25, axis=1) > 48
            bounds = np.flatnonzero(np.diff(np.r_[False, persistent, False]))
            for lo, hi in bounds.reshape(-1, 2):
                warn = True
                print(
                    f"WARNING local_band={side} {spans}=[{lo},{hi + 15}) manual review",
                    file=sys.stderr,
                )

        warn = (warn or severe or detail > 12 or colour > 24 or run >= 8
                or (abs(offset) >= 4 and gain >= 1.6))
        severity = "rework" if severe else "minor" if warn else "ok"
        if severe or (warn and worst == "ok"):
            worst = severity
        print(
            f"{'WARNING' if warn else 'OK'} seam={side} rgb={colour:.2f} sharpness={detail:.2f} stripe_{spans}={run} jump={jump:.2f} offset={offset} gain={gain:.2f} metric={method} severity={severity}",
            file=sys.stderr,
        )

    return worst


def require_seams(canvas, start, width, vertical, *, native_verified=False):
    if seams(canvas, start, width, vertical,native_verified=native_verified) == "rework":
        raise ValueError("severe seam: 拒绝保存，请重扩问题侧后重新合成")


def main():
    p = argparse.ArgumentParser(
        description=__doc__,
        allow_abbrev=False,
        epilog=(
            "frame: recipe, presentation, XPan bar-scale. frame/preview: width, fit, "
            "crop focal or smart-crop, grid, rich and grade controls. outpaint-canvas: "
            "target-width, left-frac or target-height, top-frac. merge: generated, meta, inherited format. "
            "All: format, strip-bars, straighten, overwrite. --self-check [--strict] runs alone."
        ),
    )
    if sys.argv[1:] in (["--self-check"],["--self-check","--strict"]):
        from PIL import features

        import vision

        print("CMS", bool(SRGB), "FreeType", features.check("freetype2"))
        cjk = bool(preview_font()[0])
        print("CJK", cjk)
        ok = vision.diagnostics() and bool(SRGB) and features.check("freetype2") and cjk
        return int("--strict" in sys.argv and not ok)
    p.add_argument(
        "--require-protection",
        action="store_true",
        help="require working face, hand and body detectors with smart-crop",
    )
    p.add_argument("input")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--format", choices=FORMATS, default="xpan")
    p.add_argument("--finish", action="store_true", help="brand texture and dynamic range (F+)")
    p.add_argument("--subject-style",choices=tuple(subject_colour.STYLES),default="natural")
    p.add_argument("--subject-original", action="store_true", help="selective only: preserve white-mask pixels exactly in PNG")
    for flag in ("--gray-point","--colour-point"):
        p.add_argument(flag,nargs=3,type=int,action="append",default=[],metavar=("X","Y","R"),
                       help="refine a connected colour patch within radius R on the corrected photo")
    p.add_argument("--subject-trimap",type=Path,help="0 gray, 128 keep mask, 255 colour, before crop")
    p.add_argument("--subject-mask", type=Path, help="selective colour: corrected L PNG or auto for local people")
    p.add_argument("--depth-map", type=Path, help="auto with focus mask, or corrected L PNG, far 0, sharp 128, near 255")
    p.add_argument("--focus-mask", type=Path, help="aligned grayscale PNG, white keeps subject sharp")
    p.add_argument("--rich", action="store_true", help="selective midtone colour (R+)")
    p.add_argument("--original-gamut", action="store_true", help="restore pre-calibration gamut limit")
    p.add_argument("--legacy", action="store_true", help="original positive/negative/bleach grading")
    p.add_argument("--recipe", choices=[*PHOTO_RECIPES, "auto"], default="positive")
    p.add_argument(
        "--mode",
        choices=["frame", "outpaint-canvas", "preview", "merge"],
        default="frame",
    )
    p.add_argument(
        "--straighten",
        type=float,
        default=0.0,
        help="horizon correction degrees, judged visually",
    )
    p.add_argument("--fit", choices=["crop", "pad"], default="crop")
    p.add_argument(
        "--presentation",
        choices=["landscape", "phone"],
        default="landscape",
        help="phone = rotate 90 CW into portrait canvas like the references",
    )
    p.add_argument(
        "--smart-crop",
        action="store_true",
        help="protect detected faces/hands and maximize saliency",
    )
    p.add_argument("--look-direction",choices=("left","right","neutral"),
                   help="override inferred head direction for smart crop")
    p.add_argument("--subject-rect", type=int, nargs=4, action="append", default=[],
                   metavar=("L","T","R","B"), help="required corrected rectangle, repeatable with --smart-crop")
    p.add_argument("--focal-rect", type=int, nargs=4, metavar=("L","T","R","B"),
                   help="soft rectangle in corrected pixels for --smart-crop")
    p.add_argument("--focal-x", type=float)
    p.add_argument("--focal-y", type=float)
    p.add_argument("--auto-strength",action="store_true",help="trial strength and noise-aware grain for auto")
    p.add_argument("--strength", type=float, default=1.0)
    p.add_argument("--grain", type=float, default=1.0)
    p.add_argument(
        "--vignette",
        type=float,
        default=1.0,
        help="corner shading multiplier (0 disables)",
    )
    p.add_argument(
        "--hdf", type=float, default=0.0, help="GR HDF highlight diffusion 0-1"
    )
    p.add_argument(
        "--drc", type=float, default=0.0, help="GR dynamic-range compensation 0-1"
    )
    p.add_argument(
        "--clarity", type=float, default=0.0, help="GR mid-frequency clarity 0-1"
    )
    p.add_argument(
        "--bar-scale",
        type=float,
        default=None,
        help="letterbox bar scale; default xpan landscape=0.25 (van-calibrated ~5.5%% bars), phone=1.0 (full-screen reference)",
    )
    bars = p.add_mutually_exclusive_group()
    bars.add_argument("--strip-bars", action="store_true")
    bars.add_argument("--photo-rect", nargs=4, type=int, metavar=("X","Y","R","B"),
                      help="confirmed photo rectangle after EXIF, exclusive right/bottom")
    p.add_argument(
        "--grid",
        choices=["none", "thirds", "golden", "diagonal", "fibonacci"],
        default=None,
        help="overlay composition grid for checking framing",
    )
    p.add_argument(
        "--width", type=int, default=0, help="output content width px (0 = native)"
    )
    p.add_argument(
        "--left-frac",
        type=float,
        default=0.5,
        help="outpaint: fraction of new width added on the left (0-1)",
    )
    p.add_argument(
        "--overwrite",
        action="store_true",
        help="allow replacing existing output files (never the input)",
    )
    p.add_argument("--generated", type=Path)
    p.add_argument("--meta", type=Path)
    p.add_argument("--target-width", type=int, help="intermediate canvas width")
    p.add_argument("--top-frac", type=float, default=.5, help="fraction added above")
    p.add_argument("--target-height", type=int, help="intermediate portrait height")
    p.add_argument("--screen-size", help="exact portrait aspect, e.g. 1206x2622")
    p.add_argument("--seam-meta", type=Path, help="recheck full merged frame after grading")
    p.add_argument("--previous-meta",type=Path,help="resume a verified intermediate merge, inherit framing and previous seams")
    p.add_argument("--studio",action="store_true",
                   help="require smart protection and default to automatic recipe and strength")
    args = p.parse_args()
    explicit = {a.split("=")[0] for a in sys.argv[1:] if a.startswith("--")}
    if args.studio:
        if args.mode not in ("preview","frame") or args.seam_meta:
            p.error("--studio is for initial framing, use --seam-meta without --studio after merge")
        args.smart_crop = args.require_protection = True
        if "--recipe" not in explicit:
            args.recipe="auto"
        if args.recipe=="selective" and args.subject_mask is None:
            args.subject_mask=Path("auto")
        if (args.recipe=="auto" and not args.subject_mask and
                not explicit.intersection({"--grain","--strength"})):
            args.auto_strength=True
    if args.previous_meta:
        if args.mode!="outpaint-canvas" or args.strip_bars or args.photo_rect or args.straighten:
            p.error("resume with an unmodified merged image and --mode outpaint-canvas")
        if any(a.split("=")[0] in ("--format","--screen-size","--left-frac","--top-frac","--target-width","--target-height") for a in sys.argv[1:]):
            p.error("framing is inherited from previous metadata")
        try:
            args.previous=expansion.read(args.previous_meta)
        except (OSError,ValueError) as exc:
            p.error(str(exc))
        args.format=args.previous.get("format")
        if not isinstance(args.format,str) or args.format not in FORMATS:
            p.error("invalid previous format")
        screen=args.previous.get("screen_size")
        if screen is not None:
            try:
                screen_ratio(screen,FORMATS[args.format]["ratio"])
            except ValueError as exc:
                p.error(str(exc))
            args.screen_size="x".join(map(str,screen))
    if (args.gray_point or args.colour_point) and not args.subject_mask:
        p.error("mask points require --subject-mask auto or an explicit mask")
    if args.subject_trimap and not args.subject_mask:
        p.error("--subject-trimap requires --subject-mask auto or an explicit mask")
    if args.subject_mask is not None:
        if args.mode not in ("frame","preview"):
            p.error("--subject-mask requires frame or preview")
        if args.mode=="frame" and args.recipe not in ("auto","selective"):
            if not any(a.split("=")[0]=="--recipe" for a in sys.argv[1:]):
                args.recipe="auto"
            else:
                p.error("--subject-mask requires --recipe auto or selective")
    if (args.focus_mask or args.depth_map) and (args.subject_mask or args.recipe=="selective"):
        p.error("selective and optical masks are separate effects")
    if args.depth_map and ((args.focus_mask is not None)!=(str(args.depth_map)=="auto") or args.mode not in ("frame","preview")):
        p.error("depth auto requires --focus-mask, explicit depth PNG must be used alone in frame/preview")
    if (args.finish or args.depth_map or args.focus_mask) and (args.legacy or args.original_gamut):
        p.error("finish and focus mask require current rendering")
    if args.rich and (args.legacy or args.original_gamut):
        p.error("--rich conflicts with --legacy and --original-gamut")
    if args.format.startswith("portrait") and args.presentation == "phone":
        p.error("portrait formats cannot use --presentation phone")
    if args.screen_size is not None:
        try:
            args.screen_size = list(map(int, args.screen_size.split("x")))
            screen_ratio(args.screen_size, FORMATS[args.format]["ratio"])
        except ValueError:
            p.error("use --screen-size WxH with a portrait format")
    if args.seam_meta and args.mode != "frame":
        p.error("--seam-meta requires frame")
    if args.target_height is not None and args.mode != "outpaint-canvas":
        p.error("--target-height requires outpaint-canvas")
    if args.auto_strength and ("--strength" in explicit or "--grain" in explicit or
            args.mode not in ("preview","frame") or (args.mode=="frame" and args.recipe!="auto")):
        p.error("--auto-strength requires auto or preview without fixed strength/grain")
    if args.look_direction and not args.smart_crop:
        p.error("--look-direction requires --smart-crop")
    if args.subject_rect and not args.smart_crop:
        p.error("--subject-rect requires --smart-crop")
    if args.focal_rect and not args.smart_crop:
        p.error("--focal-rect requires --smart-crop")
    if args.require_protection and not args.smart_crop:
        p.error("--require-protection requires --smart-crop")
    ignored = set()
    if args.mode != "frame":
        ignored.update(("recipe", "presentation", "bar-scale"))
    if args.mode=="preview" and args.recipe=="selective":
        ignored.discard("recipe")
    if args.subject_original and "--subject-style" in explicit and args.subject_style!="original":
        p.error("use either --subject-original or --subject-style")
    if args.subject_original:
        args.subject_style="original"
    args.subject_original=args.subject_style=="original"
    if "--subject-style" in explicit and (args.mode not in ("frame","preview") or
            (args.mode=="frame" and args.recipe not in ("auto","selective"))):
        p.error("--subject-style requires selective or auto")
    if args.subject_original and (args.mode not in ("frame","preview") or
            (args.mode=="frame" and args.recipe not in ("selective","auto"))):
        p.error("--subject-original requires selective or auto")
    if args.mode not in ("frame", "preview"):
        ignored.update(
            "width fit rich finish focus-mask strength grain vignette hdf drc clarity grid focal-x focal-y".split()
        )
    if args.mode != "outpaint-canvas":
        ignored.update(("left-frac", "top-frac"))
    if args.fit == "pad":
        ignored.update(("focal-x", "focal-y"))
    if args.format != "xpan":
        ignored.add("bar-scale")
    for key in sorted(ignored):
        if "--" + key in explicit:
            print(f"WARNING ignored --{key} in this mode", file=sys.stderr)
    args.explicit = explicit
    if not 0 <= args.width <= 32768:
        p.error("reduce width to 0..32768")
    if args.smart_crop and (
        args.mode not in ("frame", "preview")
        or args.fit != "crop"
        or args.focal_x is not None
        or args.focal_y is not None
    ):
        p.error("--smart-crop requires frame/preview, crop and no manual focal")
    if args.focal_x is None:
        args.focal_x = 0.5
    if args.focal_y is None:
        args.focal_y = 0.5
    if (args.mode == "merge") != bool(args.generated and args.meta) or (
        args.mode != "merge" and (args.generated or args.meta)
    ):
        p.error("merge requires --generated and --meta exclusively")
    if args.target_width is not None and args.mode != "outpaint-canvas":
        p.error("--target-width requires outpaint-canvas")
    if (
        args.mode in ("frame", "preview")
        and args.width
        and round(args.width / FORMATS[args.format]["ratio"]) < 1
    ):
        p.error("width produces zero height")
    # Validate before touching any file: out-of-range focus used to save an
    # all-black frame and report success.
    for name in ("focal_x", "focal_y", "hdf", "drc", "clarity", "left_frac", "top_frac"):
        v = getattr(args, name)
        if not math.isfinite(v) or not 0 <= v <= 1:
            p.error(f"--{name.replace('_', '-')} must be within [0, 1], got {v}")
    for name,limit in (("strength",3),("grain",8),("vignette",4)):
        v = getattr(args, name)
        if not math.isfinite(v) or v < 0 or v > limit:
            p.error(f"--{name} must be a finite number within 0..{limit}, got {v}")
    if args.bar_scale is not None and (
        not math.isfinite(args.bar_scale) or not 0 <= args.bar_scale <= MAX_BAR_SCALE
    ):
        p.error(f"--bar-scale must be a finite number within 0..{MAX_BAR_SCALE}")
    if not math.isfinite(args.straighten) or abs(args.straighten) >= 45:
        p.error("--straighten must be within (-45, 45) degrees")
    return publish(args,p)


class StartExpansion(Exception):
    """Leave the frame transaction before publishing the expansion kit."""


def publish(args,p):
    # Output guard: never overwrite the input; existing outputs need opt-in.
    out_path = Path(args.output)
    if args.mode in ("merge", "outpaint-canvas") and out_path.suffix.lower() != ".png":
        out_path = out_path.with_suffix(".png")  # lossless: JPEG breaks zero-diff
        args.output = str(out_path)
    targets = [out_path]
    if args.mode == "outpaint-canvas":
        targets += [
            out_path.with_name(out_path.stem + "_mask.png"),
            out_path.with_name(out_path.stem + "_prompt.txt"),
            out_path.with_name(out_path.stem + "_meta.json"),
        ]
    in_path = Path(args.input)
    sources = [in_path] + ([args.generated, args.meta] if args.generated else [])
    if args.previous_meta:
        sources.append(args.previous_meta)
    if args.seam_meta:
        sources.append(args.seam_meta)
    if args.subject_trimap:
        sources.append(args.subject_trimap)
    if args.focus_mask:
        sources.append(args.focus_mask)
    if args.depth_map and str(args.depth_map)!="auto":
        sources.append(args.depth_map)
    if args.subject_mask is not None and str(args.subject_mask)!="auto":
        sources.append(args.subject_mask)
    for t in targets:
        if any(
            t.resolve() == src.resolve() or (t.exists() and t.samefile(src))
            for src in sources
        ):
            p.error(f"refusing to overwrite input: {t}")
        if t.is_symlink() or (t.exists() and (not args.overwrite or not t.is_file())):
            p.error(
                f"unsafe or existing output: {t} (use --overwrite for regular files)"
            )
    try:
        with staged(targets, args.overwrite) as dest:
            message = render(args, p, dest)
    except StartExpansion:
        original = args.output
        args.output = str(out_path.with_name(out_path.stem + "_outpaint.png"))
        args.mode = "outpaint-canvas"
        args.smart_crop = False
        print(f"status=outpaint-canvas pending_generation=1 requested={original}", file=sys.stderr)
        return publish(args,p)
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        p.error(str(exc))
    print(message)
    return 0


def render(args, p, dest):
    with Image.open(args.input) as raw:
        budget(raw.size)
        exif = raw.getexif().get(274, 1)
        im = working_rgb(raw, p)
    hint = "landscape" if im.width >= im.height else "portrait"
    if im.height > im.width:
        # Advisory only. JPEG ringing at the inner edge must not hide side bars.
        grey = np.asarray(im.convert("L"))
        n = max(1, im.width // 25)
        sides = (grey[:, :n], grey[:, -n:])
        if (
            all(np.percentile(side, 95) <= 22 and side.std() < 4 for side in sides)
            and np.percentile(grey, 85) > 28
        ):
            hint = "possible-phone"
    print(f"EXIF={exif} orientation={hint} size={im.size}", file=sys.stderr)
    if hint != "landscape":
        print(
            "Check sideways content before cropping or rotating again.", file=sys.stderr
        )
    if args.strip_bars or args.photo_rect:
        im = strip_bars(im, rect=args.photo_rect)
    if args.straighten:
        im, tilt = straighten(im, args.straighten)
        print(f"straighten tilt={tilt:.2f}deg size={im.size}")
    ratio = screen_ratio(args.screen_size, FORMATS[args.format]["ratio"])

    if args.mode == "merge":
        if args.meta.stat().st_size > 65536:
            p.error("oversized metadata")
        try:
            meta = json.loads(args.meta.read_text())
        except RecursionError:
            p.error("invalid nested metadata")
        with Image.open(args.generated) as raw:
            generated = working_rgb(raw, p)
        x = validate(
            meta,
            im,
            generated,
            args.format if "--format" in args.explicit else None,
            FORMATS,
        )
        if args.screen_size and args.screen_size != meta.get("screen_size"):
            p.error("screen size conflicts with metadata")
        top = meta["paste_y"]
        vertical = generated.height > im.height
        # Reject displaced or unrelated centres before restoring original pixels.
        ref = np.asarray(im.convert("L"), dtype=np.int16)
        patch = np.asarray(
            generated.crop((x, top, x + im.width, top+im.height)).convert("L"), dtype=np.int16
        )
        check_alignment(ref, patch, p, vertical)
        # Corresponding blocks, including isoluminant colour boundaries.
        for y in range(0, im.height, 256):
            for i in range(0, im.width, 256):
                r, b = min(im.width, i + 256), min(im.height, y + 256)
                a = im.crop((i, y, r, b))
                z = generated.crop((i+x, y+top, r+x, b+top))
                if a.tobytes() == z.tobytes():
                    continue
                for channel in ("Cb", "Cr"):
                    u, v = (
                        np.asarray(pic.convert("YCbCr").getchannel(channel), np.int16)
                        for pic in (a, z)
                    )
                    if np.ptp(u) >= 24 and np.max(abs(u - v)) >= 8:
                        print(f"chroma={channel} block={i},{y}")
                        check_alignment(u, v, p, vertical)
        generated.paste(im, (x, top))
        require_seams(generated, top if vertical else x, im.height if vertical else im.width, vertical)
        generated.save(dest, icc_profile=SRGB_BYTES)
        verify(dest, im, x, top)
        if meta.get("history"):
            expansion.history(generated,meta,FORMATS,require_seams)
        state="ready_for_grade" if target(generated.size,meta["ratio"])==generated.size else "next_canvas"
        return f"merged={args.output} status={state}"
    rect = None
    subject_mask = None
    if args.subject_mask is not None and args.mode in ("frame","preview"):
        subject_mask = subject_colour.load_mask(im,args.subject_mask)
        if args.gray_point or args.colour_point:
            subject_mask=subject_colour.refine(im,subject_mask,args.gray_point,args.colour_point)
        if args.subject_trimap:
            subject_mask=subject_colour.constrain(subject_mask,args.subject_trimap)
    if args.smart_crop:
        import vision

        for left, top, right, bottom in args.subject_rect:
            if not (0 <= left < right <= im.width and 0 <= top < bottom <= im.height):
                p.error("invalid --subject-rect for corrected input")
        detected = vision.detect(im)
        regions = vision.protected(detected, args.require_protection)
        faces = [box for k,res in detected.items() if k in ("face","yunet") for box in res.boxes]
        cues = [cue for res in detected.values() for cue in res.cues]
        direction = args.look_direction
        if direction is None and len(faces)==len(cues)==1:
            direction = cues[0][0]
        if direction=="neutral":
            direction = None
        from matching import person_area
        bodies,props,objects = [],[],[]
        try:
            person_area(im, boxes=bodies, props=props, objects=objects if args.studio else None)
        except (ImportError, OSError, RuntimeError) as exc:
            if args.require_protection:
                p.error(f"body detector required: {exc}")
            print(f"WARNING body detector unavailable: {exc}", file=sys.stderr)
        if bodies:
            regions.append((min(b[0] for b in bodies),min(b[1] for b in bodies),
                            max(b[2] for b in bodies),max(b[3] for b in bodies)))
            print(f"body_union={regions[-1]}", file=sys.stderr)
        if objects and not (bodies or args.subject_rect or subject_mask or args.focal_rect):
            regions.extend(objects)
            for obj in objects:
                print(f"object_lock={obj}",file=sys.stderr)
        if props:
            regions.extend(props)
            print(f"attached={len(props)}",file=sys.stderr)
        regions.extend(args.subject_rect)
        if str(args.depth_map)=="auto":
            with Image.open(args.focus_mask) as lock:
                if lock.mode!="L" or lock.format!="PNG" or lock.size!=im.size or lock.getextrema()!=(0,255):
                    p.error("automatic depth needs corrected L PNG subject lock")
                regions.append(lock.point(lambda v:255 if v>=128 else 0).getbbox())
        if subject_mask is not None:
            regions.append(subject_mask.point(lambda v: 255 if v>=128 else 0).getbbox())
        # An upper skyline feature may carry little global saliency.
        # Preserve the tip and reassess the foreground with the new cut.
        if (args.studio and not (regions or args.focal_rect or args.focus_mask)
                and im.width < im.height*ratio and ratio>=1):
            from skyline import crown
            peak=crown(im)
            if peak:
                regions.append(peak)
                print(f"skyline_lock={peak}",file=sys.stderr)
        try:
            composition = {}
            rect = vision.choose(im, ratio, regions, args.focal_rect, report=composition,
                                 faces=faces,direction=direction,eyes=[y for _,y in cues])
            composition.update(look=direction,eye_count=len(cues))
            print("composition=" + json.dumps(composition), file=sys.stderr)
            # A lone face/hand proposal cannot establish the full extent
            # of a subject. Check the wider scene even when such a box fits.
            if args.studio and not (bodies or objects or args.focal_rect or args.subject_rect or subject_mask or args.focus_mask):
                reason=vision.structure_risk(im,rect,composition)
                if reason:
                    print("structure_lock="+reason,file=sys.stderr)
                    regions.append((0,0,im.width,im.height))
                    raise vision.CropConflict("unresolved scene structure")
        except vision.CropConflict:
            # Grow along the missing dimension. Avoid the edge occupied by a
            # person when the opposite edge is free.
            axis = int(im.width > im.height * ratio)
            length = im.size[axis]
            near = min(b[axis] for b in regions) < .04*length
            far = max(b[axis+2] for b in regions) > .96*length
            if near != far:
                option = "top_frac" if axis else "left_frac"
                setattr(args,option,float(far))
                args.explicit.add("--"+option.replace("_","-"))
            args.expansion_source = digest(im)
            raise StartExpansion from None
        except ValueError as exc:
            p.error(str(exc))
        print(f"smart_crop={rect} protected={len(regions)}", file=sys.stderr)
    if subject_mask is not None:
        subject_mask,_ = compose(subject_mask,ratio,args.fit,args.width,args.focal_y,args.focal_x,rect)
        subject_colour.validate_mask(subject_mask,subject_mask.size)
    depth_map = None
    if args.depth_map and str(args.depth_map)!="auto":
        with Image.open(args.depth_map) as depth:
            if depth.format!="PNG" or depth.mode!="L" or depth.size!=im.size:
                p.error("expected corrected L PNG depth map")
            depth_map,_ = compose(depth,ratio,args.fit,args.width,args.focal_y,args.focal_x,rect)
    focus_mask = None
    if args.focus_mask:
        with Image.open(args.focus_mask) as mask:
            if mask.format != "PNG" or mask.mode != "L" or mask.size != im.size:
                p.error("expected L PNG matching corrected image before crop")
            if str(args.depth_map)=="auto":
                from optics import estimate
                raw_depth = estimate(im,mask)
                depth_map,_ = compose(raw_depth,ratio,args.fit,args.width,args.focal_y,args.focal_x,rect)
                lock,_ = compose(mask,ratio,args.fit,args.width,args.focal_y,args.focal_x,rect)
                depth_map.paste(128,(0,0,*depth_map.size),lock.point(lambda x:255 if x==255 else 0))
            else:
                focus_mask, _ = compose(mask,ratio,args.fit,args.width,args.focal_y,args.focal_x,rect)
            if focus_mask is not None and focus_mask.getextrema() != (0,255):
                p.error("focus mask must contain black background and white subject")
    if args.mode == "preview":
        if args.recipe == "selective" and subject_mask is None:
            framed, _ = compose(im,ratio,args.fit,args.width,args.focal_y,args.focal_x,rect)
            subject_mask = subject_colour.load_mask(framed,"auto")
        print(
            "Preview shows content only, without presentation rotation or matte.",
            file=sys.stderr,
        )
        sheet = preview_sheet(
            im,
            ratio,
            args.focal_y,
            args.focal_x,
            strength=args.strength, auto_strength=args.auto_strength,
            grain=args.grain,
            vignette=args.vignette,
            hdf=args.hdf,
            drc=args.drc,
            clarity=args.clarity,
            fit=args.fit,
            width=args.width,
            grid=args.grid or "thirds",
            rect=rect, legacy=args.legacy, original_gamut=args.original_gamut, rich=args.rich, finish=args.finish, depth_map=depth_map, focus_mask=focus_mask, subject_mask=subject_mask, subject_original=args.subject_original, subject_style=args.subject_style,
        )
        sheet.save(dest, icc_profile=SRGB_BYTES, quality=95, subsampling=0)
        return f"saved={args.output} size={sheet.size} recipes={sheet.info['recipes']}"
    if args.mode == "outpaint-canvas":
        automatic = hasattr(args, "expansion_source")
        if automatic and args.expansion_source != digest(im):
            p.error("source changed before expansion")
        fw, fh = target(im.size, ratio)
        vertical = fh > im.height
        # Preserve explicit horizontal-canvas CLI refusal for already wide photos.
        # Smart framing and an explicit height request can extend them vertically.
        previous=getattr(args,"previous",None)
        if previous:
            for child,parent,px,py in expansion.chain(im,previous,FORMATS):
                v=child.height!=parent.height
                require_seams(child,py if v else px,parent.height if v else parent.width,v)
            fraction=previous.get("fraction",.5)
            if type(fraction) not in (float,int) or not 0<=fraction<=1:
                p.error("invalid expansion fraction")
            name="top_frac" if vertical else "left_frac"
            setattr(args,name,fraction)
            args.explicit.add("--"+name.replace("_","-"))
        if automatic or previous:
            sizes=expansion.steps(im.height,fh) if vertical else expansion.steps(im.width,fw)
            if not sizes:
                p.error("already at final size")
            if vertical:
                args.target_height=sizes[0]
            else:
                args.target_width=sizes[0]
        if vertical and ratio >= 1 and not automatic and args.target_height is None:
            p.error("already wider than requested; use --target-height for vertical expansion")
        if fw <= im.width and not vertical:
            p.error("already at/above target ratio; use --mode frame")
        if vertical:
            if args.target_width is not None or "--left-frac" in args.explicit:
                p.error("use --target-height and --top-frac for vertical expansion")
            tw, th = fw, fh if args.target_height is None else args.target_height
            if not im.height < th <= fh:
                p.error("intermediate height outside expansion range")
        else:
            if args.target_height is not None or "--top-frac" in args.explicit:
                p.error("use --target-width and --left-frac for horizontal expansion")
            tw, th = fw if args.target_width is None else args.target_width, fh
            if not im.width < tw <= fw:
                p.error("intermediate width outside expansion range")
        canvas = Image.new("RGB", budget((tw, th)))
        mask = Image.new("L", canvas.size, 255)
        dw, dh = tw-im.width, th-im.height
        x = round(dw*args.left_frac) if "--left-frac" in args.explicit else dw//2
        top = round(dh*args.top_frac) if "--top-frac" in args.explicit else dh//2
        canvas.paste(im, (x, top))
        mask.paste(0, (x, top, x+im.width, top+im.height))
        out = dest
        canvas.save(out, icc_profile=SRGB_BYTES)
        verify(out, im, x, top)
        mask_path = out.with_name(out.stem + "_mask.png")
        mask.save(mask_path)
        prompt_path = out.with_name(out.stem + "_prompt.txt")
        meta_path = out.with_name(out.stem + "_meta.json")
        meta = dict(
            version=2,
            format=args.format,
            final_width=fw,
            sha256=digest(im),
            canvas_sha256=digest(canvas),
            canvas=list(canvas.size),
            original=list(im.size),
            paste_x=x,
            paste_y=top,
            left_px=x,
            right_px=dw-x,
            ratio=ratio,
        )
        if ratio < 1 or vertical:
            meta.update(version=3, top_px=top, bottom_px=dh-top, final_height=fh,
                        screen_size=args.screen_size)
        meta.update(state="pending_generation",fraction=args.top_frac if vertical else args.left_frac,
                    remaining=expansion.steps(th,fh) if vertical else expansion.steps(tw,fw),
                    history=expansion.append(previous) if previous else [])
        prompt_path.write_text(prompt(meta))
        meta_path.write_text(json.dumps(meta))
        return (
            f"canvas={args.output} {canvas.size} mask={mask_path.name} prompt={prompt_path.name} meta={meta_path.name} "
            f"expand_px={dw+dh} left={x} right={dw-x} top={top} bottom={dh-top} "
            f"({100*(dw/im.width+dh/im.height):.0f}% {'taller' if vertical else 'wider'})"
        )

    content, box = compose(
        im, ratio, args.fit, args.width, args.focal_y, args.focal_x, rect
    )
    if args.seam_meta:
        if args.seam_meta.stat().st_size > 65536:
            p.error("oversized metadata")
        try:
            m = json.loads(args.seam_meta.read_text())
        except RecursionError:
            p.error("invalid nested metadata")
        pw, ph = content.size
        if (not isinstance(m, dict) or m.get("canvas") != list(im.size)
                or m.get("ratio") != ratio or m.get("screen_size") != args.screen_size or args.fit != "crop"
                or target(im.size, ratio) != im.size):
            p.error("seam check requires matching full final canvas")
        coords = [m.get(k) for k in ("paste_x", "paste_y", "right_px", "bottom_px")]
        if m.get("version") == 2:
            coords[3] = 0
        if any(type(n) is not int or n < 0 for n in coords):
            p.error("invalid seam coordinates")
        x, y, right, bottom = coords
        if x+right >= im.width or y+bottom >= im.height:
            p.error("invalid original bounds")
        # Bind the seam positions to the lossless restored centre, before grading.
        original = im.crop((x, y, im.width-right, im.height-bottom))
        validate(m, original, im, args.format, FORMATS)
        del original
        vertical = bool(y or bottom)
        scale = ph/im.height if vertical else pw/im.width
        start = round((y if vertical else x)*scale)
        end = (ph if vertical else pw)-round((bottom if vertical else right)*scale)
        if (start >= end or (start == 0 and (x or y))
                or (end == (ph if vertical else pw) and (bottom or right))):
            p.error("invalid seam span")
    if args.recipe == "auto":
        selection = {}
        context=im if args.fit=="crop" and im.size!=content.size else None
        if args.seam_meta:
            for _,context,_,_ in expansion.chain(im,m,FORMATS):
                pass
        scores = recommend(content,context,
                           selection,subject_mask,auto_strength=args.auto_strength,subject_style=args.subject_style,strength=args.strength,grain_scale=args.grain,
                           vignette=args.vignette,rich=args.rich,finish=args.finish,legacy=args.legacy,
                           original_gamut=args.original_gamut,hdf=args.hdf,drc=args.drc,
                           clarity=args.clarity,depth_map=depth_map, focus_mask=focus_mask)
        subject_mask = selection.get("mask",subject_mask)
        args.recipe = next(iter(scores))
        args.strength = selection.get("strength",args.strength)
        args.grain = selection.get("grain_scale",args.grain)
    if args.subject_original and args.recipe != "selective":
        p.error("--subject-original requires a selected person, specify --subject-mask")
    if args.recipe=="selective":
        ignored_effects = sorted(args.explicit.intersection(
            {"--auto-strength","--rich","--finish","--focus-mask","--depth-map","--strength","--grain","--vignette",
             "--hdf","--drc","--clarity","--legacy","--original-gamut"}))
        if ignored_effects:
            print("WARNING selective ignores", *ignored_effects, file=sys.stderr)
        if subject_mask is None:
            subject_mask = subject_colour.load_mask(content,"auto")
        print("selective: neutral background, grade effects bypassed. Use PNG for exact pixels.",file=sys.stderr)
    if args.seam_meta and (focus_mask is not None or depth_map is not None):
        require_seams(content, start, end-start, vertical)
    graded = grade(
        content,
        args.recipe,
        args.strength,
        args.grain,
        vignette=args.vignette,
        hdf=args.hdf,
        drc=args.drc,
        clarity=args.clarity, legacy=args.legacy, original_gamut=args.original_gamut, rich=args.rich, finish=args.finish, depth_map=depth_map, focus_mask=focus_mask, subject_mask=subject_mask, subject_original=args.subject_original, subject_style=args.subject_style,
    )
    tone_review(content, graded, args.recipe)
    content = graded
    del graded
    pw, ph = content.size
    if ratio < 1:
        print(f"safe_ltrb={safe_rect(box)}")
    if args.seam_meta:
        print(f"graded_seam_axis={'y' if vertical else 'x'} span={(start,end)}")
        reduced=scale<.60
        if reduced:
            require_seams(im,y if vertical else x,m["original"][int(vertical)],vertical)
            if m.get("history"):
                expansion.history(im,m,FORMATS,require_seams)
        def check_scaled(image,begin,span,axis):
            require_seams(image,begin,span,axis,native_verified=reduced)
        check_scaled(content, start, end-start, vertical)
        if m.get("history"):
            expansion.history(im,m,FORMATS,check_scaled,graded=content)
    content = pad(content, box, 14 if FORMATS[args.format]["matte"] else 0)
    if args.grid and args.grid != "none":
        content = composition_grid(content, args.grid)
    bar_scale = (
        args.bar_scale
        if args.bar_scale is not None
        else (1.0 if args.presentation == "phone" else 0.25)
    )
    out_im = letterbox(content, args.format, bar_scale)
    l = (out_im.width - pw) // 2
    t = (out_im.height - ph) // 2
    r, b = out_im.width - pw - l, out_im.height - ph - t
    if args.presentation == "phone":
        l, t, r, b = b, l, t, r
        out_im = out_im.rotate(-90, expand=True)  # landscape top -> portrait right
    out_im.save(dest, icc_profile=SRGB_BYTES, quality=95, subsampling=0)
    return (
        f"saved={args.output} size={out_im.size} photo_ratio={pw/ph:.6f} canvas_ratio={box[0]/box[1]:.6f} "
        f"margins_ltrb={(l,t,r,b)} photo_rect={(l,t,out_im.width-r,out_im.height-b)} "
        f"format={args.format} recipe={args.recipe}"
    )


if __name__ == "__main__":
    raise SystemExit(main())
