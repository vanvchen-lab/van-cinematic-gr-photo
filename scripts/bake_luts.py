#!/usr/bin/env python3
"""Bake the nine recipes into 33^3 .cube 3D LUTs (per-pixel transform only;
grain, vignette, halation and sky masks are spatial and stay in the script).
Use in Premiere/DaVinci/剪映 for video with the same grade."""
import sys
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0, str(Path(__file__).parent))
from cinematic_frame import RECIPES, grade

N = 33
out = Path(__file__).parent.parent / "luts"
out.mkdir(exist_ok=True)
axis = np.linspace(0, 255, N).round().astype(np.uint8)
# .cube order: red fastest, then green, then blue
lattice = np.stack(np.meshgrid(axis, axis, axis, indexing="ij"), -1)
img = Image.fromarray(lattice.reshape(N * N, N * N, 3) if False else
                      lattice.transpose(2, 1, 0, 3).reshape(N, N * N, 3).repeat(1, 0).reshape(N * N, N, 3).transpose(1, 0, 2).reshape(N * N, N, 3))
# Simpler: build rows of N*N pixels (b,g) x N (r)
rows = []
for b in axis:
    for g in axis:
        rows.append(np.stack([axis, np.full(N, g), np.full(N, b)], 1))
img = Image.fromarray(np.array(rows, dtype=np.uint8))
for name in RECIPES:
    graded = np.asarray(grade(img, name, grain_scale=0, vignette=0, spatial=False))
    lines = [f'TITLE "van-{name}"', f"LUT_3D_SIZE {N}", "DOMAIN_MIN 0 0 0", "DOMAIN_MAX 1 1 1"]
    for row in graded:
        for px in row:
            lines.append(f"{px[0]/255:.6f} {px[1]/255:.6f} {px[2]/255:.6f}")
    (out / f"van-{name}.cube").write_text("\n".join(lines) + "\n")
    print("baked", name)
