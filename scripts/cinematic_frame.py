#!/usr/bin/env python3
"""van cinematic + Ricoh GR photo framing/grading.

Deterministic grade + letterbox measured from van's 20 reference photos:
  xpan      content 2.66:1, bars each ~5.5% landscape or 16.6% phone
  univisium content 2:1,    charcoal matte border ~5.5% on a 2:1 canvas
Outpaint mode writes a canvas + mask (white = generate) + prompt file.
Requires Pillow + numpy.
"""

# Configure only the standalone CLI process before importing NumPy.
import os
if __name__ == "__main__":
    from render_runtime import configure_cli_threads
    configure_cli_threads()

# Compatibility exports for callers and LUT tools.
import expansion
import subject_colour
from cli import main
from colour_io import SRGB, SRGB_BYTES, working_rgb
from decision import clipped_tiles, shortlist, tune
from emulsion import develop
from framing import (
    MAX_BAR_SCALE,
    compose,
    composition_grid,
    crop_to_ratio,
    focus_offset,
    letterbox,
    pad,
    safe_rect,
    straighten,
    strip_bars,
)
from grading import EFFECT_ROWS, defocus, grade, grain_field
from matching import rank
from photo_config import FORMATS
from pipeline import publish, render
from preview import preview_font, preview_sheet, recommend
from protection import StartExpansion
from quality import tone_review, verify
from recipes import (
    BRANDS,
    COLOUR_FINISH,
    DISPLAY_LABELS,
    FINISH,
    LABELS,
    LEGACY,
    MONO,
    PHOTO_RECIPES,
    RECIPES,
    RICH,
    recipe_table,
)
from safeguards import budget, digest, prompt, screen_ratio, staged, target, validate
from seams import (
    check_alignment,
    edge_samples,
    flat_step,
    require_seams,
    seam_displacement,
    seam_metrics,
    seam_run,
    seams,
    wide_bands,
)


if __name__ == "__main__":
    raise SystemExit(main())
