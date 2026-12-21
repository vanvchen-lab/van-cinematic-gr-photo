from colour_io import SRGB
from preview import preview_font


def check(strict, full=False):
    from PIL import features

    import vision
    import platform, sys
    print("Python", platform.python_version(), sys.executable, platform.system())
    print("models", vision.models())

    print("CMS", bool(SRGB), "FreeType", features.check("freetype2"))
    cjk = bool(preview_font()[0])
    print("CJK", cjk)
    ok = vision.diagnostics(full) and bool(SRGB) and features.check("freetype2") and cjk
    return int(strict and not ok)
