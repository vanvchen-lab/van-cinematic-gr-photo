"""Prepare a lossless base from a visually identified platform overlay."""
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from photo_input import open_photo
from colour_io import SRGB_BYTES, working_rgb, check_alignment_metadata
from inspection import inspect_repair
from photo_config import DEFAULTS
from safeguards import staged
from spatial_effects import draft_stroke_windows


def action(kind, keep=False):
    policy = DEFAULTS["overlay"]
    if keep or kind in policy["exclude"] or kind == "none":
        return "keep"
    if kind not in policy["remove"] or policy["default"] != "clean_first":
        raise ValueError("classify the overlay visually before local repair")
    return "clean_first"


def read_mask(path, size):
    with Image.open(path) as item:
        if item.format != "PNG" or item.mode != "L" or item.size != size:
            raise ValueError("use a single aligned L PNG in upright coordinates")
        # PNG L images can carry tRNS: a visually transparent 255-valued
        # pixel must not silently authorize a repair. Match all other masks.
        check_alignment_metadata(item)
        return item.copy()


def white_strokes(image, regions, protected=None):
    """Draft only. Require visually classified white lettering and manual review."""
    result = Image.new("L", image.size)
    for l,t,r,b in regions:
        if not (0 <= l < r <= image.width and 0 <= t < b <= image.height):
            raise ValueError("check the reviewed upright lettering rectangle")
        crop = image.crop((l,t,r,b))
        rgb = np.asarray(crop, dtype=np.int16)
        y = crop.convert("L")
        light = np.asarray(y, dtype=np.int16)
        low = np.asarray(y.filter(ImageFilter.MinFilter(21)),dtype=np.int16)
        spread = np.ptp(rgb,axis=2)
        bright = (rgb.min(2) >= 155) & (spread < 60)
        # Keep the fixed-size glyph path, including tiny camera overlays on
        # large files. Only allow a broader morphology where the reviewed
        # ROI actually contains a bright interior at least 21px thick.
        # Entirely flat white shapes and scene text are never authorized by
        # brightness: this is still a draft restricted to reviewed lettering.
        wide,join,edge_size,med = draft_stroke_windows(image.width,crop.size)
        thick_area = None
        if wide > 21 and min(crop.size) >= 21:
            # Avoid a larger costly neighborhood over an unreasonably broad
            # selection. Require a narrower, visually reviewed lettering ROI.
            if crop.width*crop.height>4_000_000:
                raise ValueError("lettering rectangle too broad; review individual marks")
            seeds = Image.fromarray(bright.astype("uint8"))
            interior = seeds.filter(ImageFilter.MinFilter(21))
            if interior.getbbox():
                thick_area = np.asarray(interior.filter(ImageFilter.MaxFilter(wide)))>0
                enlarged = np.asarray(y.filter(ImageFilter.MinFilter(wide)),dtype=np.int16)
                low = np.where(thick_area,enlarged,low)
        # Use bright near-neutral seeds. Include antialiased neighbours
        # only where they still stand out against the local background.
        core = bright & (light-low >= 52)
        if ((l and core[:,0].any()) or (t and core[0].any())
                or (r<image.width and core[:,-1].any()) or (b<image.height and core[-1].any())):
            raise ValueError("a bright stroke hits the rectangle edge; review the whole mark and include a margin")
        core_image = Image.fromarray(core.astype("uint8"))
        near = np.asarray(core_image.filter(ImageFilter.MaxFilter(3)))
        if thick_area is not None and join>3:
            near = np.where(thick_area,np.asarray(core_image.filter(ImageFilter.MaxFilter(join))),near)
        strokes = core | ((near > 0) & (light-low >= 25) & (spread<76))
        # White platform lettering may have a dark keyline. Compare it with
        # its surroundings, without treating a rectangle as authorisation.
        stroke_image = Image.fromarray(strokes.astype("uint8"))
        edge = np.asarray(stroke_image.filter(ImageFilter.MaxFilter(5)))
        context = np.asarray(y.filter(ImageFilter.MedianFilter(7)),dtype=np.int16)
        if thick_area is not None:
            if edge_size>5:
                edge = np.where(thick_area,np.asarray(stroke_image.filter(ImageFilter.MaxFilter(edge_size))),edge)
            if med>7:
                context = np.where(thick_area,np.asarray(y.filter(ImageFilter.MedianFilter(med)),dtype=np.int16),context)
        shadow = (edge>0) & (light+6<context)
        strokes |= shadow
        if not core.any() or strokes.mean() > .64:
            raise ValueError("ambiguous lettering, use a reviewed stroke mask")
        tile = Image.fromarray(strokes.astype("uint8")*255)
        result.paste(255,(l,t,r,b),tile)
    if protected is not None and np.any((np.asarray(result)>0)&(np.asarray(protected)>0)):
        raise ValueError("draft overlaps a protected area; refine the selection")
    return result


def prepare(source, mark, output, protected=None, candidate=None, *, border=0):
    if output.suffix.lower() != ".png":
        raise ValueError("use a new lossless PNG for the clean base")
    if output.exists() or output.is_symlink():
        raise ValueError("output exists; keep all original files")
    with open_photo(source) as raw:
        before = working_rgb(raw)
    footprint = read_mask(mark,before.size)
    people = read_mask(protected,before.size) if protected else None
    mask = np.asarray(footprint)
    if np.any((mask != 0) & (mask != 255)) or not mask.any() or mask.all():
        raise ValueError("use binary, nonempty individual glyphs, not a full mask")
    if people is not None and np.any((mask != 0) & (np.asarray(people) != 0)):
        raise ValueError("overlay overlaps a protected area; route to visual review")
    if candidate:
        with Image.open(candidate) as raw:
            if raw.format != "PNG" or getattr(raw,"n_frames",1) != 1:
                raise ValueError("use a full-size repaired PNG")
            cleaned = working_rgb(raw)
        if cleaned.size != before.size:
            raise ValueError("candidate must have the same upright dimensions")
    else:
        from native_runtime import opencv
        cv = opencv()
        # A small radius works for narrow overlaid strokes. Never touch
        # scene text or infer locations from corners or colour alone.
        # Ignore the antialiased border when estimating the background.
        # Composite back through the original reviewed mask only.
        support = mask.copy()
        if border:
            support = cv.dilate(support, np.ones((3,3),np.uint8), iterations=border)
            if people is not None:
                support[np.asarray(people)>0] = 0
            if support.all():
                raise ValueError("no usable background remains for repair")
        fill = cv.inpaint(np.array(before), support, 3., cv.INPAINT_TELEA)
        cleaned = Image.fromarray(fill)
    after = Image.composite(cleaned, before, footprint)
    with staged([output], False) as dest:
        after.save(dest, format="PNG", icc_profile=SRGB_BYTES)
        with Image.open(dest) as raw:
            result = inspect_repair(before, working_rgb(raw), footprint, people)
    return dict(result, action="clean_first", source=str(output), size=before.size)


def main():
    # Match frame/merge command failures without changing successful repair
    # JSON. Automation must be able to recognize a refused repair.
    from cli import CommandParser
    p=CommandParser(description=__doc__)
    p.add_argument("source",type=Path)
    p.add_argument("--kind",choices=("platform","nickname","icon","sign","scene","subtitle","none"),
                   default="platform")
    p.add_argument("--mask",type=Path)
    p.add_argument("--white-roi",nargs=4,type=int,action="append",metavar=("L","T","R","B"),
                   help="draft a mask for visually identified white lettering only, inspect before repair")
    p.add_argument("--protected",type=Path)
    p.add_argument("--sample-border",type=int,choices=(0,1,2,3),default=0,
                   help="ignore adjacent edge pixels when sampling, never expand the write mask")
    p.add_argument("--candidate",type=Path)
    p.add_argument("--keep-watermark",action="store_true")
    p.add_argument("-o","--output",type=Path)
    args=p.parse_args()
    try:
        if not args.source.is_file():
            raise ValueError("input is missing")
        if action(args.kind,args.keep_watermark) == "keep":
            result=dict(action="keep",source=str(args.source))
        elif args.white_roi:
            dest=args.output
            if (not dest or dest.suffix.lower()!=".png" or dest.exists() or dest.is_symlink()
                    or args.mask or args.candidate):
                raise ValueError("draft mode requires a separate new PNG only, without --mask or --candidate")
            with open_photo(args.source) as raw:
                source=working_rgb(raw)
            people=read_mask(args.protected,source.size) if args.protected else None
            draft=white_strokes(source,args.white_roi,people)
            with staged([dest],False) as path:
                draft.save(path,format="PNG")
            result=dict(action="review_mask",mask=str(dest),source=str(args.source))
        else:
            if not args.mask or not args.output:
                raise ValueError("supply the reviewed stroke mask and a new output PNG")
            result=prepare(args.source,args.mask,args.output,args.protected,args.candidate,
                           border=args.sample_border)
        print(json.dumps(result,ensure_ascii=False))
    except (OSError,ValueError,RuntimeError,ImportError) as exc:
        p.error(str(exc))


if __name__=="__main__":
    main()
