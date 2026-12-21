#!/usr/bin/env python3
"""Regression tests for the 2026-12-21 dual-audit fixes. Run after any edit."""

import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
from cinematic_frame import crop_to_ratio, grade, preview_sheet

SCRIPT = Path(__file__).parent / "cinematic_frame.py"
fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" {detail}" if detail else ""))
    if not ok:
        fails.append(name)


def main():
    if not __debug__:
        raise SystemExit("optimized Python disables assertions")
    fails.clear()
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        src = td / "i.png"
        Image.new("RGB", (600, 400), (200, 80, 40)).save(src)
        h0 = hashlib.md5(src.read_bytes()).hexdigest()
        r = subprocess.run(
            [sys.executable, str(SCRIPT), str(src), "-o", str(src)],
            capture_output=True,
            text=True,
        )
        check(
            "overwrite-input refused",
            r.returncode != 0 and hashlib.md5(src.read_bytes()).hexdigest() == h0,
        )
        out = td / "o.jpg"
        out.write_bytes(b"x")
        r = subprocess.run(
            [sys.executable, str(SCRIPT), str(src), "-o", str(out)],
            capture_output=True,
            text=True,
        )
        check("existing-output refused", r.returncode != 0 and out.read_bytes() == b"x")
        r = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                str(src),
                "-o",
                str(td / "b.jpg"),
                "--focal-y",
                "2",
            ],
            capture_output=True,
            text=True,
        )
        check(
            "focal out of range refused",
            r.returncode != 0 and not (td / "b.jpg").exists(),
        )
        # outpaint: forced PNG + meta + left-frac
        r = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                str(src),
                "-o",
                str(td / "c.jpg"),
                "--mode",
                "outpaint-canvas",
                "--format",
                "univisium",
                "--left-frac",
                "0.25",
            ],
            capture_output=True,
            text=True,
        )
        check(
            "outpaint png+meta",
            r.returncode == 0
            and (td / "c.png").exists()
            and (td / "c_meta.json").exists(),
            r.stdout.strip()[-80:],
        )

    # exact-ratio passthrough (merged outpaint must not lose a row/col)
    im = Image.new("RGB", (1968, 740))
    check("exact ratio passthrough", crop_to_ratio(im, 2.66).size == (1968, 740))
    # mono stays grey at any strength
    red = Image.new("RGB", (64, 64), (255, 0, 0))
    for recipe in ("mono", "hardmono"):
        for st in (0.9, 1.0, 1.1):
            a = np.asarray(grade(red, recipe, strength=st))
            check(
                f"{recipe} grey @{st}",
                bool((a[..., 0] == a[..., 1]).all() and (a[..., 1] == a[..., 2]).all()),
            )
    # DRC monotonic on grey ramp
    ramp = Image.fromarray(
        np.tile(np.arange(256, dtype=np.uint8), (100, 1))[..., None].repeat(3, 2)
    )
    for drc in (0.6, 1.0):
        a = np.asarray(grade(ramp, "mono", grain_scale=0, vignette=0, drc=drc))[
            50, :, 0
        ].astype(int)
        check(
            f"drc monotonic @{drc}",
            bool((np.diff(a) >= 0).all()),
            f"min diff {np.diff(a).min()}",
        )
    # clarity: no big halo at hard edge
    edge = Image.fromarray(
        np.where(np.arange(512)[None, :] < 256, 64, 192)
        .astype(np.uint8)
        .repeat(100, 0)[..., None]
        .repeat(3, 2)
    )
    a = np.asarray(grade(edge, "mono", grain_scale=0, vignette=0, clarity=0.8))[
        50, :, 0
    ].astype(int)
    check(
        "clarity halo capped",
        a[250] >= a[100] - 12 and a[261] <= a[400] + 12,
        f"{a[100]}/{a[250]} {a[261]}/{a[400]}",
    )
    # preview responds to formal params
    base = Image.new("RGB", (600, 400), (120, 140, 180))
    p1 = np.asarray(preview_sheet(base, 2.66, 0.5, 0.5, strength=1.0))
    p2 = np.asarray(preview_sheet(base, 2.66, 0.5, 0.5, strength=0.5))
    check(
        "preview honours strength",
        not np.array_equal(p1[26:191, :440], p2[26:191, :440]),
    )
    # LUT bake path: same colour, different position -> same result (spatial=False)
    img = Image.new("RGB", (100, 100), (96, 96, 96))
    a = np.asarray(grade(img, "bluehour", grain_scale=0, vignette=0, spatial=False))
    check(
        "lut position-independent",
        bool((a == a[0, 0]).all()),
        str(a[0, 0]) + " vs " + str(a[-1, -1]),
    )
    if os.getenv("VAN_NO_ROTATION") == "1":
        print("SKIP straighten")
    else:
        # strip-before-straighten order via CLI
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            im2 = Image.new("RGB", (600, 400), (0, 0, 0))
            im2.paste(Image.new("RGB", (600, 300), (255, 255, 255)), (0, 50))
            im2.save(td / "w.png")
            r = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    str(td / "w.png"),
                    "-o",
                    str(td / "w2.png"),
                    "--bar-scale",
                    "0",
                    "--strip-bars",
                    "--straighten",
                    "5",
                    "--grain",
                    "0",
                ],
                capture_output=True,
                text=True,
            )
            assert r.returncode == 0, r.stderr
            pixels = np.asarray(Image.open(td / "w2.png"))
            corners = [
                int(pixels[y, x].min())
                for y in (slice(0, 8), slice(-8, None))
                for x in (slice(0, 8), slice(-8, None))
            ]
            check("strip+straighten content corners", min(corners) > 100, str(corners))

    print("FAILURES:", fails if fails else "none")
    raise SystemExit(1 if fails else 0)


if __name__ == "__main__":
    main()
