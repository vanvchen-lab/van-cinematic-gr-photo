"""Offline sRGB LUT acceptance and local registration controls. Run in the venv."""

import colour
import numpy as np
import PyOpenColorIO as ocio
from PIL import Image
from skimage.metrics import structural_similarity
from skimage.registration import phase_cross_correlation

from bake_luts import OUT, RECIPES, grade


def registration(ref, patch):
    """Report correction and residual on corresponding blocks, never opposite seam sides."""
    shift, _, _ = phase_cross_correlation(ref, patch, upsample_factor=4)
    score, field = structural_similarity(ref, patch, data_range=255, full=True)
    return shift, score, np.unravel_index(field.argmin(), field.shape)


def lab(rgb):
    return colour.XYZ_to_Lab(colour.sRGB_to_XYZ(rgb))


def main(rich=False):
    root = OUT / "rich" if rich else OUT
    if not __debug__:
        raise SystemExit("optimized Python disables assertions")
    rng = np.random.default_rng(7)
    ref = rng.integers(0, 256, (128, 128), dtype=np.uint8)
    patch = np.roll(ref, (20, -6), (0, 1))
    shift, score, _ = registration(ref, patch)
    np.testing.assert_allclose(shift, (-20, 6))
    patch = ref.copy()
    patch[40:70, 70:100] = 255 - patch[40:70, 70:100]
    _, score, (y, x) = registration(ref, patch)
    assert 40 <= y < 70 and 70 <= x < 100 and score < 1
    print("registration", shift, "local SSIM", score, "worst", y, x)
    cards = [
        [222, 171, 137],
        [115, 78, 62],
        [197, 133, 105],
        [175, 62, 44],
        [87, 128, 32],
        [255, 0, 0],
        [0, 255, 0],
        [0, 0, 255],
        [255, 0, 255],
        [0, 255, 255],
        [255, 255, 0],
    ]
    codes = np.vstack(
        [
            rng.integers(1, 255, (4096, 3)),
            np.repeat(np.arange(256)[:, None], 3, 1),
            cards,
        ]
    ).astype(np.uint8)
    rgb = codes.astype(np.float32) / 255
    # Full-range BT.709 OETF and nominal 8-bit video range. Same primaries and D65.
    video = (16 + 219 * colour.models.oetf_BT709(colour.models.eotf_sRGB(rgb))) / 255
    recovered = colour.models.eotf_inverse_sRGB(
        colour.models.oetf_inverse_BT709((video * 255 - 16) / 219)
    )
    np.testing.assert_allclose(recovered, rgb, atol=1e-5)
    totals = []
    for name in RECIPES:
        ref = (
            np.asarray(grade(Image.fromarray(codes[:, None]), name, spatial=False, rich=rich))[
                :, 0
            ]
            / 255.0
        )
        for method in (ocio.INTERP_LINEAR, ocio.INTERP_TETRAHEDRAL):
            transform = ocio.FileTransform(
                src=str(root / f"van-{name}.cube"), interpolation=method
            )
            cpu = (
                ocio.Config.CreateRaw().getProcessor(transform).getDefaultCPUProcessor()
            )
            actual = np.ascontiguousarray(recovered, dtype=np.float32)
            cpu.applyRGB(actual)
            err = abs(actual - ref).max(axis=1) * 255
            delta = colour.delta_E(lab(actual), lab(ref), method="CIE 2000")
            metrics = [
                err.max(),
                np.percentile(err, 95),
                delta.max(),
                np.percentile(delta, 95),
            ]
            print(name, method, *np.round(metrics, 4))
            assert np.isfinite(metrics).all() and metrics[1] < 6 and metrics[3] < 3
            if name == "standard":
                # An identity cube must stay neutral between nodes as well.
                np.testing.assert_allclose(actual, ref, atol=2e-6, rtol=0)
            totals.append(metrics)
    print("worst maxRGB p95RGB maxDE00 p95DE00", np.max(totals, axis=0))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--rich", action="store_true")
    main(parser.parse_args().rich)
