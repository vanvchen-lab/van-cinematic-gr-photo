"""Bake all per-pixel transforms and verify every 8-bit sampled node."""
import json

from pathlib import Path

import numpy as np
from PIL import Image

from cinematic_frame import RECIPES, grade
from safeguards import staged

N = 33
OUT = Path(__file__).resolve().parent.parent / "luts"


def bake(original_gamut=False):
    axis = np.linspace(0, 255, N).round().astype(np.uint8)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    nodes = np.stack((r, g, b), -1).reshape(-1, 3)
    order = np.random.default_rng(7).permutation(len(nodes))
    OUT.mkdir(exist_ok=True)
    targets = [OUT / f"van-{name}.cube" for name in RECIPES] + [OUT / "manifest.json"]
    with staged(targets, True) as first:
        tmp = first.parent
        for name in RECIPES:

            def render(data, width):
                im = Image.fromarray(data.reshape(-1, width, 3))
                return np.asarray(grade(im, name, spatial=False, original_gamut=original_gamut)).reshape(-1, 3)

            rgb = render(nodes, N)
            np.testing.assert_array_equal(render(nodes[order], N * N), rgb[order])
            path = Path(tmp) / f"van-{name}.cube"
            header = f'TITLE "van-{name}"\nLUT_3D_SIZE {N}\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1'
            np.savetxt(path, rgb / 255, fmt="%.6f", header=header, comments="")
            np.testing.assert_array_equal(
                np.rint(np.loadtxt(path, skiprows=4) * 255), rgb
            )
        profiles = {
            f"van-{name}.cube": dict(
                recipe=name, gamut="original" if original_gamut else "soft-v1", strength=1.0, input="sRGB full 0-1", output="sRGB full 0-1",
                node_bits=8, excluded=["adaptive exposure", "sky mask", "halo",
                                       "halation", "bloom tail", "grain", "vignette",
                                       "HDF", "DRC", "clarity", "HDR local contrast", "fine detail", "shadow chroma NR"])
            for name in RECIPES
        }
        (tmp / "manifest.json").write_text(json.dumps(
            dict(domain="sRGB", size=N, profiles=profiles)))
    print(len(RECIPES), len(nodes), "shuffle + readback + publication PASS")


if __name__ == "__main__":
    bake()
