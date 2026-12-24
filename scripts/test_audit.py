"""Run python3 scripts/test_audit.py [directory containing batch.json fixtures]."""

import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import cinematic_frame as c


def run(src, out, *args, fail=False):
    log = io.StringIO()
    with (
        patch.object(sys, "argv", list(map(str, ["frame", src, "-o", out, *args]))),
        contextlib.redirect_stdout(log),
        contextlib.redirect_stderr(log),
    ):
        try:
            status = c.main()
        except SystemExit as exc:
            status = exc.code
    assert status == 2 if fail else status == 0, log.getvalue()
    return log.getvalue().strip()


def grey(a):
    return Image.fromarray(a.astype("uint8")).convert("RGB")


def tone(im, **kw):
    return np.asarray(c.grade(im, "mono", grain_scale=0, vignette=0, **kw), dtype=int)[
        ..., 0
    ]


def round_two(d):
    from PIL import ImageCms

    src, gen, out = [d / f"{s}.png" for s in ("source", "generated", "result")]
    canvas = d / "canvas.png"
    create = ["--mode", "outpaint-canvas", "--overwrite"]
    merge = [
        "--mode",
        "merge",
        "--meta",
        d / "canvas_meta.json",
        "--generated",
        gen,
        "--overwrite",
    ]
    a = np.full((200, 532), 128)
    a[100:104] = 255
    grey(a[:, 66:466]).save(src)
    run(src, canvas, *create)
    for start, stop, shift in [(0, 532, 6), (66, 98, 12), (434, 466, -9), (66, 74, 6)]:
        b = a.copy()
        b[:, start:stop] = np.roll(b[:, start:stop], shift, axis=0)
        grey(b).save(gen)
        log = run(src, out, *merge, fail=True)
        assert f"dy={shift} dx=0" in log and not out.exists(), log
        print("R1", log.split("error: ")[-1], "no output")
    vertical = np.full_like(a, 128)
    vertical[:, 208:212] = 255
    grey(vertical[:, 66:466]).save(src)
    run(src, canvas, *create)
    grey(np.roll(vertical, 11, axis=1)).save(gen)
    log = run(src, out, *merge, fail=True)
    assert "dy=0 dx=11" in log and not out.exists(), log
    print("R1", log.split("error: ")[-1], "no output")
    grey(a[:, 66:466]).save(src)
    run(src, canvas, *create)
    for side, k in [("left", 66), ("right", 466)]:
        for value in (0, 255):
            for width in (1, 2, 3, 66):
                b = a.copy()
                lo = k - width if side == "left" else k
                if width < 66:
                    b[:, lo : lo + width] = value
                else:
                    # Persistent vertical step, including a high-contrast segment.
                    b[:, lo : lo + width] = 136
                    b[:18, lo : lo + width] = value
                grey(b).save(gen)
                log = run(src, out, *merge, fail=width < 66)
                line = next(s for s in log.splitlines() if f" seam={side}" in s)
                assert line.startswith("WARNING"), line
                if width == 66:
                    assert f"WARNING local_band={side}" in log
                if width == 66:
                    assert "stripe_rows=0" in line
                print("R2", value, width, line)
    for w in (266, 300):
        Image.new("RGB", (w, 100)).save(src)
        for exists in (False, True):
            target = d / "skip.png"
            if exists:
                target.write_bytes(b"prior")
            log = run(src, target, *create, fail=True)
            assert "already" in log and not list(d.glob("skip_*"))
            assert target.read_bytes() == b"prior" if exists else not target.exists()
            target.unlink(missing_ok=True)
            print("R4", w, exists, "exit 2, targets unchanged")
    lab = ImageCms.ImageCmsProfile(ImageCms.createProfile("LAB"))
    rgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
    color = Image.new("LAB", (400, 200), (145, 158, 109))
    tagged = d / "lab.tif"
    color.save(tagged, icc_profile=lab.tobytes())
    standard = ImageCms.profileToProfile(color, lab, rgb, outputMode="RGB")
    standard.save(src, icc_profile=rgb.tobytes())
    run(tagged, canvas, *create)
    generated = d / "lab-gen.tif"
    Image.new("LAB", (532, 200), color.getpixel((0, 0))).save(
        generated, icc_profile=lab.tobytes()
    )
    log = run(src, out, *merge[:-2], generated, "--overwrite")
    assert "changed_pixels=0 max_delta=0" in log and "manual" in log
    assert Image.open(out).getpixel((0, 0)) == standard.getpixel((0, 0))
    one, two = d / "one.png", d / "two.png"
    run(tagged, one)
    run(src, two)
    assert np.array_equal(Image.open(one), Image.open(two))
    for path in (one, two, canvas, out):
        assert Image.open(path).info["icc_profile"] == c.SRGB_BYTES
    print(
        "R5 LAB/sRGB identical frames, merge manual review, ICC bytes",
        len(c.SRGB_BYTES),
    )
    for mode in ("preview", "frame"):
        log = run(src, out, "--overwrite", "--mode", mode, "--width", 800, fail=True)
        assert "upscale" in log
    log = run(src, out, "--overwrite", "--fit", "pad", "--width", 800, "--bar-scale", 0)
    # Delivery rotation is enabled by default for xpan. The content box is
    # therefore measured in the rotated 301x800 output canvas.
    assert Image.open(out).getbbox() == (51, 200, 251, 600)
    print("R6 crop refused", log)
    for size, axis, box in [
        ((400, 300), "y", (0, 29, 400, 229)),
        ((300, 100), "x", (29, 0, 229, 100)),
    ]:
        Image.new("RGB", size).save(src)
        log = run(
            src, out, "--overwrite", "--format", "univisium", "--focal-" + axis, 0.29
        )
        assert f"manual_crop={box}" in log
        print("R7", box)
    assert c.focus_offset(100, 0.28999) == 28
    doc = (
        Path(c.__file__).resolve().parents[1] / "references/scene-grading.md"
    ).read_text(encoding="utf-8")
    assert c.recipe_table() in doc and len(c.RECIPES) == 37
    print("R8 generated table matches 37 recipes")
    with patch.dict(c.os.environ, VAN_CJK_FONT="/missing.ttf"):
        log = run(src, out, "--overwrite", "--mode", "preview")
        assert "WARNING font" in log and all(name + "=" in log for name in c.RECIPES)
        print("R9", next(s for s in log.splitlines() if "WARNING font" in s))
    Image.fromarray(
        np.random.default_rng(7).integers(256, size=(250, 500, 3), dtype=np.uint8)
    ).save(src)
    for fit, width in [("crop", 0), ("pad", 0), ("crop", 320), ("pad", 320)]:
        opts = [
            "--classic",  # Compare fixed geometry and rendering across all profiles.
            "--fit",
            fit,
            "--width",
            width,
            "--grid",
            "none",
            "--overwrite",
            "--strength",
            0.9,
            "--no-deliver-rotate",
        ]
        run(src, out, *opts, "--mode", "preview")
        sheet = Image.open(out)
        assert sheet.info["icc_profile"] == c.SRGB_BYTES
        row = sheet.height // ((len(c.RECIPES)+1)//2)
        for i, name in enumerate(c.RECIPES):
            run(src, one, *opts, "--recipe", name, "--bar-scale", 0)
            ref = Image.open(one).resize((440, row - 26), Image.LANCZOS)
            x, y = i % 2 * 440, i // 2 * row
            assert np.array_equal(ref, sheet.crop((x, y + 26, x + 440, y + row))), name
    print("R10", fit, width, "37/37 pixel exact")


def suite(d):
    round_two(d)
    rng = np.random.default_rng(7)
    src = d / "i.png"
    im = Image.fromarray(rng.integers(256, size=(100, 100, 3), dtype="uint8"))
    im.save(src)
    digest = lambda: hashlib.sha256(src.read_bytes()).hexdigest()
    before = digest()
    out = d / "o.png"
    hard = d / "hard.png"
    hard.hardlink_to(src)
    sym = d / "sym.png"
    sym.symlink_to(src)
    for t in (src, sym, hard):
        run(src, t, "--overwrite", fail=True)
    mask = d / "o_mask.png"
    mask.write_bytes(b"old")
    run(src, out, "--mode", "outpaint-canvas", fail=True)
    assert not out.exists() and mask.read_bytes() == b"old"
    run(src, out, "--classic")  # Atomic replacement requires a completed frame.
    inode = out.stat().st_ino
    run(src, out, "--classic", "--overwrite", "--recipe", "mono")
    assert inode != out.stat().st_ino and digest() == before
    print("01 aliases, derived collision, atomic replace PASS sha256", before)
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", nargs="?", type=Path)
    parser.add_argument("--strict-batch", action="store_true")
    args = parser.parse_args()
    folder = args.folder
    if args.strict_batch and not folder:
        parser.error("--strict-batch requires a directory")
    cases = json.loads(Path(__file__).with_name("batch.json").read_text(encoding="utf-8"))
    hits = nights = phones = 0
    if folder:
        for name, (fmt, w, h) in cases.items():
            path = folder / name
            if not path.exists():
                print("SKIP missing", name)
                continue
            with Image.open(path) as photo:
                content, box = c.compose(
                    photo, c.FORMATS[fmt]["ratio"], "crop", 0, 0.5, 0.5
                )
                assert content.size == box == photo.size == (w, h)
                hits += 1
                print("02", name, fmt, box)
        for extra in set(folder.glob("*-merged.jpg")) - {folder / n for n in cases}:
            print("SKIP unlisted", extra)
    for h in range(100, 301):
        a = Image.new("RGB", (round(h * 2.66), h))
        assert c.crop_to_ratio(a, 2.66) is a
    print("02 201 rounded widths PASS")
    print("03", run(src, d / "a.jpg", "--mode", "outpaint-canvas"))
    gen = d / "gen.png"
    merged = d / "merged.png"
    canvas = Image.fromarray(np.pad(np.asarray(im), ((0,0),(83,83),(0,0)), mode="symmetric"))
    canvas.putpixel((90, 10), (0, 0, 0))
    canvas.save(gen)
    merge = ["--mode", "merge", "--meta", d / "a_meta.json", "--generated", gen]
    print(run(src, merged, *merge))
    assert Image.open(merged).crop((83, 0, 183, 100)).tobytes() == im.tobytes()
    canvas.paste(im, (84, 0))
    canvas.save(gen)
    run(src, d / "bad.png", *merge, fail=True)
    assert not (d / "bad.png").exists()
    try:
        c.verify(gen, im, 83)
    except ValueError:
        print("03 shifted input and corrupted patch rejected")
    else:
        raise AssertionError
    sample = Image.fromarray(rng.integers(256, size=(110, 180, 3), dtype="uint8"))
    sample.paste("white", (0, 0, 180, 10))

    def tile(**kw):
        return np.asarray(c.preview_sheet(sample, 2.66, 0.5, 0.5, grid="none", **kw))[
            26:191, :440
        ]

    base = tile()
    for name, v in dict(
        strength=0.9, grain=0, hdf=0.7, drc=0.6, clarity=0.8, vignette=0, fit="pad"
    ).items():
        n = np.any(tile(**{name: v}) != base, axis=2).sum()
        assert n > 0
        print("04", name, n, "changed px")
    sample.save(d / "s.png")
    # Compare the CLI default and the ordinary-colour override with
    # their corresponding preview modes, keeping the geometry fixed.
    for flags,rich in (((),True),(("--no-rich",),False)):
        # Keep the audit geometry in the native landscape frame. Delivery
        # rotation is covered separately by R6 and test_direction.
        run(d / "s.png", d / "pad.png", "--fit", "pad", "--overwrite", "--no-deliver-rotate", *flags)
        with Image.open(d / "pad.png") as photo:
            top = (photo.height - 110) // 2
            ref = photo.crop((0, top, photo.width, top + 110)).resize((440, 165), Image.LANCZOS)
            a = tile(fit="pad",rich=rich)
            print(ref.size, a.shape, a[5, 220], a[:, 0].max(), photo.size, np.array_equal(ref, a))
            assert np.array_equal(ref, a) and a[5, 220].min() > 200 and not a[:, 0].any()
            print("04 pad marker preserved, exact frame thumbnail PASS",rich)
    ramp = np.tile(np.arange(256), (32, 1))
    for level in (0, 255, 128):
        for drc in (0, 0.6, 1):
            a = tone(grey(np.hstack((np.full_like(ramp, level), ramp))), drc=drc)[
                0, -256:
            ]
            assert np.diff(a).min() >= 0 and a[0] <= 8 and len(set(a[:40])) > 20
            print(
                "05 fill",
                level,
                "drc",
                drc,
                "min step",
                np.diff(a).min(),
                "black/white",
                a[0],
                a[-1],
                "dark levels",
                len(set(a[:40])),
            )
    for width in (256, 3):
        edge = grey(np.tile(np.where(np.arange(512) // width % 2, 192, 64), (40, 1)))
        for drc in (0, 1):
            a = tone(edge, drc=drc)
            b = tone(edge, drc=drc, clarity=0.8)
            assert np.array_equal(a, b)
            print(
                "06 stripe width",
                width,
                "DRC",
                drc,
                "levels",
                np.unique(b),
                "max change 0",
            )
    for name in ("mono", "hardmono"):
        for strength in (0.9, 1, 1.1):
            a = np.asarray(c.grade(im, name, strength))
            assert not np.ptp(a, axis=2).any()
            print("07", name, strength, "channel spread 0")
    for key, v in [
        ("width", 1),
        ("grain", -1),
        ("vignette", "inf"),
        ("strength", "nan"),
        ("bar-scale", -1),
        ("focal-x", -1),
        ("focal-y", 2),
        ("hdf", "nan"),
        ("drc", 2),
        ("clarity", -1),
        ("left-frac", 2),
    ]:
        run(src, d / "bad.png", "--" + key, v, fail=True)
        assert not (d / "bad.png").exists()
    assert c.crop_to_ratio(im, 2, 0).getpixel((0, 0)) == im.getpixel((0, 0))
    assert c.crop_to_ratio(im, 2, 1).getpixel((0, 49)) == im.getpixel((0, 99))
    print("08 11 invalid cases rejected; focal endpoints PASS")
    skip = os.getenv("VAN_NO_ROTATION") == "1"
    if skip:
        print("SKIP straighten, phone rendering and EXIF rotation")
    for x in [] if skip else (0, 50):
        bars = Image.new("RGB", (600, 400))
        bars.paste("white", (x, 50, 600 - x, 350))
        for angle in (-5, 5):
            clean = c.strip_bars(bars)
            assert clean.size == (600 - 2 * x, 300)
            assert np.asarray(c.straighten(clean, angle)[0]).min() == 255
            print("09", x, angle, "black pixels 0")
    night = grey(rng.integers(0, 20, (240, 300)))
    night.paste("white", (60, 50, 70, 60))
    assert c.strip_bars(night).size == night.size
    print("09 unframed night retained", night.size)
    for name in c.RECIPES:
        a = c.grade(im, name, spatial=False)
        assert a.getpixel((0, 0)) == c.grade(
            im.crop((0, 0, 1, 1)), name, spatial=False
        ).getpixel((0, 0))
    print("10 36 isolated pixels vs scene PASS")
    wide = d / "wide.png"
    Image.new("RGB", (2660, 1000), "white").save(wide)
    # xpan delivery is rotated clockwise by default. The explicit phone
    # presentation keeps its phone canvas dimensions while adding the same
    # delivery orientation.
    for mode, size in [("landscape", (1124, 2660)), ("phone", (1498, 2660))]:
        if skip and mode == "phone":
            continue
        params = [] if mode == "landscape" else ["--presentation", mode]
        run(wide, d / (mode + ".png"), *params)
        assert Image.open(d / (mode + ".png")).size == size
        print("11", mode, size)
    for i, (frac, w) in enumerate([(0, 266), (1, 266), (0.25, 180)]):
        path = d / f"c{i}.png"
        print(
            "12",
            run(
                src,
                path,
                "--mode",
                "outpaint-canvas",
                "--left-frac",
                frac,
                "--target-width",
                w,
            ),
        )
        x = round((w - 100) * frac)
        mask = Image.open(d / f"c{i}_mask.png")
        assert np.array_equal(
            np.asarray(mask) == 0,
            np.broadcast_to((np.arange(w) >= x) & (np.arange(w) < x + 100), (100, w)),
        )
    log = run(src, d / "sheet.png", "--classic", "--mode", "preview")
    grid = np.asarray(Image.open(d / "sheet.png"))
    assert "grid=thirds" in log
    index = list(c.RECIPES).index(log.split("recommended=")[1].split()[0])
    row = grid.shape[0] // ((len(c.RECIPES)+1)//2)

    def marked(i):
        y = i // 2 * row
        x = i % 2 * 440 + 350
        region = grid[y : y + 26, x : x + 90]
        return bool(((region[..., 0] > 220) & (region[..., 2] < 50)).any())

    assert [i for i in range(len(c.RECIPES)) if marked(i)] == [index]
    run(src, d / "plain.png", "--classic", "--mode", "preview", "--grid", "none")
    assert np.any(
        grid[26:191, 146] != np.asarray(Image.open(d / "plain.png"))[26:191, 146]
    )
    print("13", log)
    for kind in ["clean", "colour", "blur"]:
        a = np.tile(np.arange(100)[:, None] % 2 * 36 + 102, (1, 266))
        if kind == "colour":
            a[:, :83] += 65
        if kind == "blur":
            a[:, 183:] = 120
        grey(a).crop((83, 0, 183, 100)).save(d / "tex.png")
        run(d / "tex.png", d / "texc.png", "--mode", "outpaint-canvas", "--overwrite")
        grey(a).save(gen)
        log = run(
            d / "tex.png",
            merged,
            "--overwrite",
            "--mode",
            "merge",
            "--generated",
            gen,
            "--meta",
            d / "texc_meta.json",
            fail=kind != "clean",
        )
        lines = log.splitlines()
        assert sum(s.startswith("WARNING seam=") for s in lines) == int(kind != "clean")
        assert not any(s.startswith("WARNING lines=") for s in lines)
        try:
            from native_runtime import opencv
            cv2 = opencv()  # noqa: F401
        except (ImportError, OSError):
            missing = True
        else:
            missing = False
        assert (
            sum(s.startswith("WARNING OpenCV unavailable") for s in lines)
            == 2 * missing
        )
        print("R3", kind, "cv2 missing", missing)
        print("14", kind, log)
    count = 0
    for pic in (im, night, edge, grey(ramp)):
        for recipe in c.RECIPES:
            for st in (0.9, 1, 1.1):
                for v in (0, 1):

                    def render():
                        return c.grade(pic, recipe, st, hdf=v, drc=v, clarity=v)

                    a = render()
                    reference = a.tobytes()
                    b = render()
                    case = (pic.size, recipe, st, v)
                    assert a.size == b.size == pic.size and a.getbbox(), case
                    if reference != b.tobytes():
                        diff = np.abs(np.asarray(a, dtype=int) - np.asarray(b))
                        raise AssertionError((case, int(diff.max()), int(np.count_nonzero(diff)),
                                              np.argwhere(diff)[:3].tolist()))
                    count += 1
    print("15 deterministic matrix PASS", count)
    exif = Image.Exif()
    exif[274] = 6
    sample.save(d / "exif.jpg", exif=exif)
    for file, hint in [
        ("phone.png", "possible-phone"),
        ("wide.png", "landscape"),
        ("exif.jpg", "portrait"),
    ]:
        if skip and file != "wide.png":
            continue
        log = run(d / file, out, "--classic", "--overwrite", "--width", 100)
        assert "orientation=" + hint in log
        print("16", file, log.splitlines()[0])
    if folder:
        for name in ("in-c3-nightcar1", "in-c4-nightcar2", "in-i1"):
            path = folder / (name + ".jpg")
            if path.exists():
                nights += 1
                night = Image.open(path).convert("RGB")
                assert c.strip_bars(night).size == night.size
                print("09 real night retained", name, night.size)
                if name == "in-i1":
                    for v in (0, 1):
                        values = tone(night, drc=v)[545:675, 750:880]
                        print(
                            "05 stage audience",
                            v,
                            np.percentile(values, [5, 50, 95]),
                            len(np.unique(values)),
                        )
                        assert np.ptp(values) > 10
        for path in sorted(folder.glob("mine-*-rotr.jpg"))[:6]:
            log = run(path, out, "--classic", "--overwrite", "--width", 200)
            phones += 1
            print("16 real phone", path.name, log.splitlines()[0])
            assert "possible-phone" in log
    print(
        "real merged/night/phone",
        hits,
        nights,
        phones,
        "SKIP",
        len(cases) - hits,
        3 - nights,
        6 - phones,
    )
    if folder:
        status = batch_status(hits+nights+phones, len(cases)+9, args.strict_batch)
        print("REAL_BATCH", *status)
        if status[0] == "FAIL":
            raise SystemExit(1)
    else:
        print("synthetic PASS, real batch SKIP")


def batch_status(ran, expected, strict=False):
    missing = expected - ran
    state = ("FAIL" if strict else "PARTIAL") if missing else "PASS"
    return state, f"ran={ran}", f"missing={missing}"


def main():
    if not __debug__:
        raise SystemExit("optimized Python disables assertions")
    with tempfile.TemporaryDirectory() as folder:
        suite(Path(folder))


if __name__ == "__main__":
    main()
