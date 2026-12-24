"""Bake all per-pixel transforms and verify every sampled node."""
import json

from pathlib import Path

import numpy as np
from PIL import Image

from cinematic_frame import RECIPES, grade
from photo_config import RICH_PALETTE
from safeguards import staged

N = 33
OUT = Path(__file__).resolve().parent.parent / "luts"


SPATIAL_ONLY = {"selective": "Requires subject mask; no global LUT"}


def profiles_for(*, rich, original_gamut=False):
    """The static LUT contract excludes every image-dependent operation."""
    excluded = ["adaptive exposure", "sky mask", "halo", "halation", "bloom tail",
                "grain", "vignette", "HDF", "DRC", "clarity", "HDR local contrast",
                "fine detail", "shadow chroma NR", "spatial finish", "masked defocus",
                "spatial face protection", "body and hand masks", "auto selection and strength"]
    return {
        f"van-{name}.cube": dict(
            recipe=name, **({"palette": RICH_PALETTE} if rich else {}),
            gamut="original" if original_gamut else "soft-v1", strength=1.0,
            input="sRGB full 0-1", output="sRGB full 0-1",
            node_bits=8 if original_gamut else 32,
            sampling="uint8" if original_gamut else "float32", decimals=6,
            excluded=list(excluded))
        for name in RECIPES
    }


def bake(original_gamut=False, *, rich=False):
    if original_gamut and rich:
        raise ValueError("rich requires current gamut")
    out = OUT / "rich" if rich else OUT
    axis = np.linspace(0, 255, N, dtype=np.float32)
    if original_gamut:
        axis = axis.round().astype(np.uint8)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    nodes = np.stack((r, g, b), -1).reshape(-1, 3)
    order = np.random.default_rng(7).permutation(len(nodes))
    out.mkdir(parents=True, exist_ok=True)
    targets = [out / f"van-{name}.cube" for name in RECIPES] + [out / "manifest.json"]
    with staged(targets, True) as first:
        tmp = first.parent
        for name in RECIPES:

            def render(data, width):
                data = data.reshape(-1, width, 3)
                if original_gamut:
                    image = grade(Image.fromarray(data), name, spatial=False, original_gamut=True)
                    return np.asarray(image).reshape(-1, 3) / 255
                return grade(data, name, spatial=False, _lut=True, rich=rich).reshape(-1, 3)

            rgb = render(nodes, N)
            np.testing.assert_array_equal(render(nodes[order], N * N), rgb[order])
            path = Path(tmp) / f"van-{name}.cube"
            header = f'TITLE "van-{name}"\nLUT_3D_SIZE {N}\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1'
            # The archived original37 fixtures were published as Windows
            # text. Only that historical byte contract uses CRLF. Current
            # releases always hash identical LF serialization on either OS.
            newline = "\r\n" if original_gamut else "\n"
            with path.open("w", encoding="ascii", newline=newline) as stream:
                np.savetxt(stream, rgb, fmt="%.6f", header=header, comments="")
            np.testing.assert_allclose(
                np.loadtxt(path, skiprows=4), rgb, atol=5.01e-7, rtol=0
            )
        profiles = profiles_for(rich=rich, original_gamut=original_gamut)
        (tmp / "manifest.json").write_text(json.dumps(
            dict(domain="sRGB", size=N, profiles=profiles, spatial_only=SPATIAL_ONLY)), encoding="utf-8", newline="\n")
    print(len(RECIPES), len(nodes), "shuffle + readback + publication PASS")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--rich", action="store_true")
    bake(rich=parser.parse_args().rich)
