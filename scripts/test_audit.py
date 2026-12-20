"""Run python3 scripts/test_audit.py [directory containing ten *-merged.jpg]."""

import contextlib, io, sys, hashlib, tempfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
import cinematic_frame as c


def run(src, out, *args, fail=False):
    log = io.StringIO()
    with patch.object(
        sys, "argv", list(map(str, ["frame", src, "-o", out, *args]))
    ), contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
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


def suite(d):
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
    run(src, out)
    inode = out.stat().st_ino
    run(src, out, "--overwrite", "--recipe", "mono")
    assert inode != out.stat().st_ino and digest() == before
    print("01 aliases, derived collision, atomic replace PASS sha256", before)
    inputs = sorted(Path(sys.argv[1]).glob("*-merged.jpg")) if len(sys.argv) > 1 else []
    if len(sys.argv) > 1:
        assert len(inputs) == 10
    for path in inputs:
        with Image.open(path) as photo:
            content, box = c.compose(photo, 2.66, "crop", 0, 0.5, 0.5)
            assert content.size == box == photo.size
            print("02", path.name, photo.size, "->", box)
    for h in range(100, 301):
        a = Image.new("RGB", (round(h * 2.66), h))
        assert c.crop_to_ratio(a, 2.66) is a
    print("02 201 rounded widths PASS")
    print("03", run(src, d / "a.jpg", "--mode", "outpaint-canvas"))
    gen = d / "gen.png"
    merged = d / "merged.png"
    canvas = Image.open(d / "a.png").convert("RGB")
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
    run(d / "s.png", d / "pad.png", "--fit", "pad")
    photo = Image.open(d / "pad.png")
    top = (photo.height - 110) // 2
    ref = photo.crop((0, top, photo.width, top + 110)).resize((440, 165), Image.LANCZOS)
    a = tile(fit="pad")
    print(
        ref.size, a.shape, a[5, 220], a[:, 0].max(), photo.size, np.array_equal(ref, a)
    )
    assert np.array_equal(ref, a) and a[5, 220].min() > 200 and not a[:, 0].any()
    print("04 pad marker preserved, exact frame thumbnail PASS")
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
    for x in (0, 50):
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
    print("10 14 isolated pixels vs scene PASS")
    wide = d / "wide.png"
    Image.new("RGB", (2660, 1000), "white").save(wide)
    for mode, size in [("landscape", (2660, 1124)), ("phone", (1498, 2660))]:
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
    log = run(src, d / "sheet.png", "--mode", "preview")
    grid = np.asarray(Image.open(d / "sheet.png"))
    assert "grid=thirds" in log
    index = list(c.RECIPES).index(log.split("recommended=")[1].split()[0])
    row = grid.shape[0] // 7

    def marked(i):
        y = i // 2 * row
        x = i % 2 * 440 + 350
        region = grid[y : y + 26, x : x + 90]
        return bool(((region[..., 0] > 220) & (region[..., 2] < 50)).any())

    assert [i for i in range(14) if marked(i)] == [index]
    run(src, d / "plain.png", "--mode", "preview", "--grid", "none")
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
        )
        assert log.count("WARNING") == int(kind != "clean")
        print("14", kind, log)
    count = 0
    for pic in (im, night, edge, grey(ramp)):
        for recipe in c.RECIPES:
            for st in (0.9, 1, 1.1):
                for v in (0, 1):

                    def render():
                        return c.grade(pic, recipe, st, hdf=v, drc=v, clarity=v)

                    a = render()
                    assert (
                        a.size == pic.size
                        and a.tobytes() == render().tobytes()
                        and a.getbbox()
                    )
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
        log = run(d / file, out, "--overwrite", "--width", 100)
        assert "orientation=" + hint in log
        print("16", file, log.splitlines()[0])
    if inputs:
        folder = inputs[0].parent
        for name in ("in-c3-nightcar1", "in-c4-nightcar2", "in-i1"):
            path = folder / (name + ".jpg")
            if path.exists():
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
            log = run(path, out, "--overwrite", "--width", 200)
            print("16 real phone", path.name, log.splitlines()[0])
            assert "possible-phone" in log
    print("ALL PASS")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        suite(Path(folder))
