"""Run with optional MediaPipe fixture directory for integration tests."""

import sys
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

import vision
from test_audit import run


def main():
    if not __debug__:
        raise SystemExit("optimized Python disables assertions")

    im = Image.new("RGB", (400, 400), "gray")
    assert vision.choose(im, 2, []) == (0, 100, 400, 300)
    ImageDraw.Draw(im).rectangle((150, 350, 250, 380), fill="red")
    top = Image.new("RGB", im.size, "gray")
    ImageDraw.Draw(top).rectangle((149, 19, 249, 49), fill="red")
    for source in (im, top):
        box = vision.choose(source, 2, [])
        print("saliency", box)
        assert box[3] >= 381 if source is im else box[1] <= 19
    assert vision.choose(im, 2, [(10, 5, 30, 40)])[1] <= 5
    assert vision.choose(Image.new("RGB", (800, 200)), 2, [(760, 5, 800, 50)])[0] == 400
    with patch.dict(sys.modules, {"mediapipe": None, "cv2": None}):
        assert all(d.status == "unavailable" for d in vision.detect(im).values())
        assert vision.lines(im, 200, 200) is None
        assert vision.choose(im, 2, [])[3] >= 381
    print("constraints + fallback PASS")
    if len(sys.argv) == 1:
        print("SKIP model fixtures")
        return
    import os
    import tempfile

    if (vision.models() / vision.FILES["yunet"]).exists():
        original = vision.infer

        def unavailable(photo, kind):
            if kind == "face":
                raise RuntimeError("face model fault")
            return original(photo, kind)

        with Image.open(Path(sys.argv[1]) / "portrait.jpg") as photo:
            with (
                patch.object(vision, "infer", unavailable),
                patch.dict(os.environ, VAN_YUNET="1"),
            ):
                result = vision.detect(photo.convert("RGB"))
                assert result["yunet"].boxes and vision.protected(result, True)
                print("YuNet fallback PASS")
    else:
        print("SKIP YuNet")
    root = Path(sys.argv[1])
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "result.png"
        for name, kind in [("portrait", "face"), ("right_hands", "hand")]:
            src = root / (name + ".jpg")
            if kind == "hand":
                blocked = run(
                    src,
                    Path(tmp) / "too_short.png",
                    "--smart-crop",
                    "--format",
                    "univisium",
                )
                assert blocked.count("hand=") == 2 and "outpaint-canvas" in blocked
                wider = Image.new("RGB", (920, 382), "gray")
                wider.paste(Image.open(src), (100, 0))
                src = Path(tmp) / "hands.png"
                wider.save(src)
            log = run(src, out, "--smart-crop", "--format", "univisium", "--overwrite")
            print(log)
            assert kind + "=" in log
            if kind == "face":
                preview = run(
                    src,
                    Path(tmp) / "preview.png",
                    "--smart-crop",
                    "--mode",
                    "preview",
                    "--width",
                    160,
                    "--format",
                    "univisium",
                )
                if "pending_generation=1" in log:
                    assert "pending_generation=1" in preview
                    assert (Path(tmp)/"result_outpaint_meta.json").exists()
                    assert (Path(tmp)/"preview_outpaint_meta.json").exists()
                    print("preview/frame expansion match PASS")
                    continue
                crop = next(
                    line for line in log.splitlines() if line.startswith("smart_crop=")
                )
                assert crop in preview
                print("preview/frame match PASS", crop)
        src = root / "woman_hands.jpg"
        log = run(src, Path(tmp) / "blocked.png", "--smart-crop")
        print(log)
        assert "face=" in log and log.count("hand=") == 2
        assert "outpaint" in log and not (Path(tmp) / "blocked.png").exists()
        for shift in (0, 18):
            canvas = Image.new("RGB", (480, 240), "gray")
            draw = ImageDraw.Draw(canvas)
            draw.line((0, 100, 359, 100), "white", 4)
            draw.line((360, 100 + shift, 479, 100 + shift), "white", 4)
            src = Path(tmp) / "src.png"
            generated = Path(tmp) / "generated.png"
            canvas.crop((0, 0, 360, 240)).save(src)
            canvas.save(generated)
            run(
                src,
                Path(tmp) / "canvas.png",
                "--mode",
                "outpaint-canvas",
                "--format",
                "univisium",
                "--left-frac",
                0,
                "--overwrite",
            )
            log = run(
                src,
                out,
                "--mode",
                "merge",
                "--format",
                "univisium",
                "--meta",
                Path(tmp) / "canvas_meta.json",
                "--generated",
                generated,
                "--overwrite",
            )
            print(log)
            assert ("WARNING lines=right" if shift else "OK lines=right") in log
            result = vision.lines(canvas, 360, 120)
            print("shift", shift, result)
            assert result[0] and bool(result[1]) == bool(shift)
    print("vision integration ALL PASS")


if __name__ == "__main__":
    main()
