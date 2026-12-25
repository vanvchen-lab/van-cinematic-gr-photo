"""Controlled lettering on real scenes. Only audits the supplied repair."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import sys
from pathlib import Path
from photo_input import open_photo
from PIL import Image,ImageDraw,ImageOps
from inspection import inspect_repair


def check(path):
    with open_photo(path) as src:
        restored=ImageOps.exif_transpose(src).convert("RGB")
    w,h=restored.size
    ink=Image.new("L",(w,h))
    ImageDraw.Draw(ink).text((w//12,h*3//4),"TEST 0123456789",font_size=max(10,w//25),fill=255)
    ink=ink.point(lambda v: 255 if v>64 else 0)
    protected=Image.new("L",(w,h))
    protected.paste(255,(w//2,0,w,h//2))
    before=restored.copy()
    before.paste("white",(0,0,w,h),ink)
    report=inspect_repair(before,restored,ink,protected)
    assert report["outside"]==0
    stray=restored.copy()
    stray.putpixel((w//2,0),tuple(v^1 for v in restored.getpixel((w//2,0))))
    for bad,locked,reason in ((before,protected,"residual"),(stray,protected,"outside"),(restored,ink,"overlaps")):
        try:
            inspect_repair(before,bad,ink,locked)
        except ValueError as exc:
            assert reason in str(exc),exc
        else:
            raise AssertionError((path,reason))
    print(path.name,report["marked"],"PASS")


if __name__=="__main__":
    for name in sys.argv[1:]:
        check(Path(name))
