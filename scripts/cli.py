"""van cinematic + Ricoh GR photo framing/grading.

Deterministic grade + letterbox measured from van's 20 reference photos:
  xpan      content 2.66:1, bars each ~5.5% landscape or 16.6% phone
  univisium content 2:1,    charcoal matte border ~5.5% on a 2:1 canvas
Outpaint mode writes a canvas + mask (white = generate) + prompt file.
Requires Pillow + numpy.
"""

import argparse
import expansion
import math
import subject_colour
import sys
from environment import check
from framing import MAX_BAR_SCALE
from PIL import Image
from photo_input import open_photo
from pathlib import Path
from photo_config import DEFAULTS, DELIVERY_ROTATE_DEFAULT, FORMATS
from pipeline import publish
from recipes import PHOTO_RECIPES
from safeguards import screen_ratio


class CommandParser(argparse.ArgumentParser):
    def error(self, message):
        from workflow import event
        event("failed", error=str(message))
        super().error(message)


def _source_orientation(path):
    """Return the displayed orientation after applying the source EXIF tag."""
    try:
        with open_photo(path, header_only=True) as image:
            w,h=image.size
            if image.getexif().get(274) in (5,6,7,8):
                w,h=h,w
            return "portrait" if h > w else "landscape"
    except (OSError, ValueError, TypeError):
        return None


def parser():
    p = CommandParser(
        description=__doc__,
        allow_abbrev=False,
        epilog=(
            "Initial frame/preview use studio with editing controls unless --classic, pad or manual focal. frame: recipe, presentation, XPan bar-scale. frame/preview: width, fit, "
            "crop focal or smart-crop, grid, rich and grade controls. outpaint-canvas: "
            "target-width, left-frac or target-height, top-frac. merge: generated, meta, inherited format. "
            "All: format, strip-bars, straighten, overwrite. --self-check [--strict [--full-models]] runs alone."
        ),
    )
    p.add_argument(
        "--require-protection",
        action="store_true",
        help="require working face, hand and body detectors with smart-crop",
    )
    p.add_argument("--narrow-bands",action="store_true",help="grade wide prints in 24-row bands; retain hard pixel limits")
    p.add_argument("--depth-compose",action="store_true",help="use MiDaS depth layers to break framing ties")
    p.add_argument("--choice-log",action="store_true",help="include input SHA-256 for optional local feedback")
    p.add_argument("--preferences",type=Path,help="optional local JSON list of confirmed scene/recipe choices")
    p.add_argument("input")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--auto-frame",choices=("landscape","portrait"),
                   help="compare the two existing formats for the requested orientation")
    p.add_argument("--format", choices=FORMATS, default=DEFAULTS["format"])
    p.add_argument("--finish", action="store_true", help="brand texture and dynamic range (F+)")
    p.add_argument("--subject-style",choices=tuple(subject_colour.STYLES),default=DEFAULTS["subject_style"])
    p.add_argument("--subject-original", action="store_true", help="selective only: preserve white-mask pixels exactly in PNG")
    for flag in ("--gray-point","--colour-point"):
        p.add_argument(flag,nargs=3,type=int,action="append",default=[],metavar=("X","Y","R"),
                       help="refine a connected colour patch within radius R on the corrected photo")
    p.add_argument("--subject-trimap",type=Path,help="0 gray, 128 keep mask, 255 colour, before crop")
    p.add_argument("--subject-mask", type=Path, help="selective colour: corrected L PNG or auto for local people")
    p.add_argument("--depth-map", type=Path, help="auto with focus mask, or corrected L PNG, far 0, sharp 128, near 255")
    p.add_argument("--focus-mask", type=Path, help="aligned grayscale PNG, white keeps subject sharp")
    colour = p.add_mutually_exclusive_group()
    colour.add_argument("--rich", action="store_true", default=None,
                        help="enhanced midtone colour (R+, default for current frame/preview)")
    colour.add_argument("--no-rich", dest="rich", action="store_false", default=None,
                        help="use ordinary colour without R+ for this image")
    p.add_argument("--original-gamut", action="store_true", help="restore pre-calibration gamut limit")
    p.add_argument("--legacy", action="store_true", help="original positive/negative/bleach grading")
    p.add_argument("--recipe", choices=[*PHOTO_RECIPES, "auto"], default=DEFAULTS["classic_recipe"])
    p.add_argument(
        "--mode",
        choices=["frame", "outpaint-canvas", "preview", "merge"],
        default="frame",
    )
    p.add_argument(
        "--straighten",
        type=float,
        default=0.0,
        help="horizon correction degrees, judged visually",
    )
    p.add_argument("--fit", choices=["crop", "pad"], default="crop")
    p.add_argument(
        "--presentation",
        choices=["landscape", "phone"],
        default="landscape",
        help="phone = full XPan bars, landscape = thin bars. Delivery rotation is separate",
    )
    delivery = p.add_mutually_exclusive_group()
    delivery.add_argument(
        "--deliver-rotate",
        dest="deliver_rotate",
        action="store_true",
        default=DELIVERY_ROTATE_DEFAULT,
        help="rotate xpan and univisium delivery 90 degrees clockwise for phone viewing (default)",
    )
    delivery.add_argument(
        "--no-deliver-rotate",
        dest="deliver_rotate",
        action="store_false",
        help="keep xpan and univisium delivery in landscape orientation",
    )
    p.add_argument(
        "--smart-crop",
        action="store_true",
        help="protect detected faces/hands and maximize saliency",
    )
    p.add_argument("--look-direction",choices=("left","right","neutral"),
                   help="override inferred head direction for smart crop")
    p.add_argument("--subject-rect", type=int, nargs=4, action="append", default=[],
                   metavar=("L","T","R","B"), help="required corrected rectangle, repeatable with --smart-crop")
    p.add_argument("--focal-rect", type=int, nargs=4, metavar=("L","T","R","B"),
                   help="soft rectangle in corrected pixels for --smart-crop")
    p.add_argument("--focal-x", type=float)
    p.add_argument("--focal-y", type=float)
    p.add_argument("--auto-strength",action="store_true",help="trial strength and noise-aware grain for auto")
    p.add_argument("--strength", type=float, default=1.0)
    p.add_argument("--grain", type=float, default=1.0)
    p.add_argument(
        "--vignette",
        type=float,
        default=1.0,
        help="corner shading multiplier (0 disables)",
    )
    p.add_argument(
        "--hdf", type=float, default=0.0, help="GR HDF highlight diffusion 0-1"
    )
    p.add_argument(
        "--drc", type=float, default=0.0, help="GR dynamic-range compensation 0-1"
    )
    p.add_argument(
        "--clarity", type=float, default=0.0, help="GR mid-frequency clarity 0-1"
    )
    p.add_argument(
        "--bar-scale",
        type=float,
        default=None,
        help="letterbox bar scale; default xpan landscape=0.25 (van-calibrated ~5.5%% bars), phone=1.0 (full-screen reference)",
    )
    bars = p.add_mutually_exclusive_group()
    bars.add_argument("--strip-bars", action="store_true")
    bars.add_argument("--photo-rect", nargs=4, type=int, metavar=("X","Y","R","B"),
                      help="confirmed photo rectangle after EXIF, exclusive right/bottom")
    p.add_argument(
        "--grid",
        choices=["none", "thirds", "golden", "diagonal", "fibonacci"],
        default=None,
        help="overlay composition grid for checking framing",
    )
    p.add_argument(
        "--width", type=int, default=0, help="output content width px (0 = native)"
    )
    p.add_argument(
        "--left-frac",
        type=float,
        default=0.5,
        help="outpaint: fraction of new width added on the left (0-1)",
    )
    p.add_argument(
        "--overwrite",
        action="store_true",
        help="allow replacing existing output files (never the input)",
    )
    p.add_argument("--generated", type=Path)
    p.add_argument("--meta", type=Path)
    p.add_argument("--target-width", type=int, help="intermediate canvas width")
    p.add_argument("--top-frac", type=float, default=.5, help="fraction added above")
    p.add_argument("--target-height", type=int, help="intermediate portrait height")
    p.add_argument("--screen-size", help="exact portrait aspect, e.g. 1206x2622")
    p.add_argument("--seam-meta", type=Path, help="recheck full merged frame after grading")
    p.add_argument("--previous-meta",type=Path,help="resume a verified intermediate merge, inherit framing and previous seams")
    p.add_argument("--full-preview",action="store_true",help="Use requested/native width for studio proofing")
    p.add_argument("--studio",action="store_true",
                   help="require smart protection and default to automatic recipe and strength")
    p.add_argument("--classic", action="store_true",
                   help="use positive and centre crop defaults for old commands")
    return p


def main():
    if sys.argv[1:] in (["--self-check"], ["--self-check", "--strict"],
                        ["--self-check", "--strict", "--full-models"]):
        return check("--strict" in sys.argv, "--full-models" in sys.argv)
    p = parser()
    args = p.parse_args()
    explicit = {a.split("=")[0] for a in sys.argv[1:] if a.startswith("--")}
    if args.full_preview and args.mode!="preview":
        p.error("--full-preview requires preview")
    if args.classic and args.studio:
        p.error("--studio and --classic are mutually exclusive")
    initial = args.mode in ("frame","preview") and not args.seam_meta
    manual = args.fit == "pad" or args.focal_x is not None or args.focal_y is not None
    if initial and not args.classic and not manual:
        args.studio = True
    # Studio follows the displayed content, not old screenshot bars. Avoid
    # decoding twice: if corrections can change orientation, defer the
    # implicit choice to render after applying those corrections. Explicit
    # direction and format continue to win.
    args.auto_frame_corrected = False
    if (args.studio and args.auto_frame is None and
            not explicit.intersection({"--format", "--bar-scale", "--screen-size"})):
        if args.strip_bars or args.photo_rect or args.straighten:
            args.auto_frame_corrected = True
        else:
            orientation = _source_orientation(args.input)
            if orientation is not None:
                args.auto_frame = orientation
                print(f"auto_frame_source={orientation}", file=sys.stderr)
    if args.auto_frame:
        if not args.studio or explicit.intersection({"--format","--bar-scale","--screen-size"}):
            p.error("--auto-frame requires studio without fixed format, bars or screen size")
        args.format="portrait195" if args.auto_frame=="portrait" else "xpan"
    if args.studio:
        if args.mode not in ("preview","frame") or args.seam_meta:
            p.error("--studio is for initial framing, use --seam-meta without --studio after merge")
        args.smart_crop = args.require_protection = True
        if "--recipe" not in explicit:
            args.recipe=DEFAULTS["studio_recipe"]
        if args.recipe=="selective" and args.subject_mask is None:
            args.subject_mask=Path("auto")
        if (args.recipe=="auto" and not args.subject_mask and
                not explicit.intersection({"--grain","--strength"})):
            args.auto_strength=True
    if args.previous_meta:
        if args.mode!="outpaint-canvas" or args.strip_bars or args.photo_rect or args.straighten:
            p.error("resume with an unmodified merged image and --mode outpaint-canvas")
        if any(a.split("=")[0] in ("--format","--screen-size","--left-frac","--top-frac","--target-width","--target-height") for a in sys.argv[1:]):
            p.error("framing is inherited from previous metadata")
        try:
            args.previous=expansion.read(args.previous_meta)
        except (OSError,ValueError) as exc:
            p.error(str(exc))
        args.format=args.previous.get("format")
        if not isinstance(args.format,str) or args.format not in FORMATS:
            p.error("invalid previous format")
        screen=args.previous.get("screen_size")
        if screen is not None:
            try:
                screen_ratio(screen,FORMATS[args.format]["ratio"])
            except ValueError as exc:
                p.error(str(exc))
            args.screen_size="x".join(map(str,screen))
    if (args.gray_point or args.colour_point) and not args.subject_mask:
        p.error("mask points require --subject-mask auto or an explicit mask")
    if args.subject_trimap and not args.subject_mask:
        p.error("--subject-trimap requires --subject-mask auto or an explicit mask")
    if args.subject_mask is not None:
        if args.mode not in ("frame","preview"):
            p.error("--subject-mask requires frame or preview")
        if args.mode=="frame" and args.recipe not in ("auto","selective"):
            if not any(a.split("=")[0]=="--recipe" for a in sys.argv[1:]):
                args.recipe=DEFAULTS["studio_recipe"]
            else:
                p.error("--subject-mask requires --recipe auto or selective")
    if (args.focus_mask or args.depth_map) and (args.subject_mask or args.recipe=="selective"):
        p.error("selective and optical masks are separate effects")
    if args.depth_map and ((args.focus_mask is not None)!=(str(args.depth_map)=="auto") or args.mode not in ("frame","preview")):
        p.error("depth auto requires --focus-mask, explicit depth PNG must be used alone in frame/preview")
    if (args.finish or args.depth_map or args.focus_mask) and (args.legacy or args.original_gamut):
        p.error("finish and focus mask require current rendering")
    if args.rich is None:
        args.rich = (DEFAULTS["rich"] and args.mode in ("frame","preview")
                     and not (args.classic or args.legacy or args.original_gamut))
    if args.rich and (args.legacy or args.original_gamut):
        p.error("--rich conflicts with --legacy and --original-gamut")
    if args.format.startswith("portrait") and args.presentation == "phone":
        p.error("portrait formats cannot use --presentation phone")
    if args.screen_size is not None:
        try:
            args.screen_size = list(map(int, args.screen_size.split("x")))
            screen_ratio(args.screen_size, FORMATS[args.format]["ratio"])
        except ValueError:
            p.error("use --screen-size WxH with a portrait format")
    if args.seam_meta and args.mode != "frame":
        p.error("--seam-meta requires frame")
    if args.target_height is not None and args.mode != "outpaint-canvas":
        p.error("--target-height requires outpaint-canvas")
    if args.auto_strength and ("--strength" in explicit or "--grain" in explicit or
            args.mode not in ("preview","frame") or (args.mode=="frame" and args.recipe!="auto")):
        p.error("--auto-strength requires auto or preview without fixed strength/grain")
    if args.depth_compose and not args.smart_crop:
        p.error("--depth-compose requires smart cropping")
    if args.look_direction and not args.smart_crop:
        p.error("--look-direction requires --smart-crop")
    if args.subject_rect and not args.smart_crop:
        p.error("--subject-rect requires --smart-crop")
    if args.focal_rect and not args.smart_crop:
        p.error("--focal-rect requires --smart-crop")
    if args.require_protection and not args.smart_crop:
        p.error("--require-protection requires --smart-crop")
    ignored = set()
    if args.mode != "frame":
        ignored.update(("recipe", "presentation", "bar-scale"))
    if args.mode=="preview" and args.recipe=="selective":
        ignored.discard("recipe")
    if args.subject_original and "--subject-style" in explicit and args.subject_style!="original":
        p.error("use either --subject-original or --subject-style")
    if args.subject_original:
        args.subject_style="original"
    args.subject_original=args.subject_style=="original"
    if "--subject-style" in explicit and (args.mode not in ("frame","preview") or
            (args.mode=="frame" and args.recipe not in ("auto","selective"))):
        p.error("--subject-style requires selective or auto")
    if args.subject_original and (args.mode not in ("frame","preview") or
            (args.mode=="frame" and args.recipe not in ("selective","auto"))):
        p.error("--subject-original requires selective or auto")
    if args.mode not in ("frame", "preview"):
        ignored.update(
            "width fit rich no-rich finish focus-mask strength grain vignette hdf drc clarity grid focal-x focal-y".split()
        )
    if args.mode != "outpaint-canvas":
        ignored.update(("left-frac", "top-frac"))
    if args.fit == "pad":
        ignored.update(("focal-x", "focal-y"))
    if args.format != "xpan":
        ignored.add("bar-scale")
    for key in sorted(ignored):
        if "--" + key in explicit:
            print(f"WARNING ignored --{key} in this mode", file=sys.stderr)
    args.explicit = explicit
    if not 0 <= args.width <= 32768:
        p.error("reduce width to 0..32768")
    if args.smart_crop and (
        args.mode not in ("frame", "preview")
        or args.fit != "crop"
        or args.focal_x is not None
        or args.focal_y is not None
    ):
        p.error("--smart-crop requires frame/preview, crop and no manual focal")
    if args.focal_x is None:
        args.focal_x = 0.5
    if args.focal_y is None:
        args.focal_y = 0.5
    if (args.mode == "merge") != bool(args.generated and args.meta) or (
        args.mode != "merge" and (args.generated or args.meta)
    ):
        p.error("merge requires --generated and --meta exclusively")
    if args.target_width is not None and args.mode != "outpaint-canvas":
        p.error("--target-width requires outpaint-canvas")
    if (
        args.mode in ("frame", "preview")
        and args.width
        and not args.auto_frame_corrected
        and round(args.width / FORMATS[args.format]["ratio"]) < 1
    ):
        p.error("width produces zero height")
    # Validate before touching any file: out-of-range focus used to save an
    # all-black frame and report success.
    for name in ("focal_x", "focal_y", "hdf", "drc", "clarity", "left_frac", "top_frac"):
        v = getattr(args, name)
        if not math.isfinite(v) or not 0 <= v <= 1:
            p.error(f"--{name.replace('_', '-')} must be within [0, 1], got {v}")
    for name,limit in (("strength",3),("grain",8),("vignette",4)):
        v = getattr(args, name)
        if not math.isfinite(v) or v < 0 or v > limit:
            p.error(f"--{name} must be a finite number within 0..{limit}, got {v}")
    if args.bar_scale is not None and (
        not math.isfinite(args.bar_scale) or not 0 <= args.bar_scale <= MAX_BAR_SCALE
    ):
        p.error(f"--bar-scale must be a finite number within 0..{MAX_BAR_SCALE}")
    if not math.isfinite(args.straighten) or abs(args.straighten) >= 45:
        p.error("--straighten must be within (-45, 45) degrees")
    from safeguards import narrow_bands
    with narrow_bands(args.narrow_bands):
        return publish(args,p)
