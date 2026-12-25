import expansion
import sys
import json
import numpy as np
from PIL import Image
from photo_input import open_photo
from colour_io import SRGB_BYTES, working_rgb
from photo_config import FORMATS
from quality import verify
from safeguards import budget, digest, prompt, target, validate
from seams import check_alignment, seam_guard


def merge(args, p, dest, im, ratio):
    require_seams = seam_guard(args)
    meta = expansion.read(args.meta)
    with open_photo(args.generated) as raw:
        generated = working_rgb(raw, p)
    x = validate(
        meta,
        im,
        generated,
        args.format if "--format" in args.explicit else None,
        FORMATS,
    )
    if args.screen_size and args.screen_size != meta.get("screen_size"):
        p.error("screen size conflicts with metadata")
    args.format = meta["format"]
    args.screen_size = meta.get("screen_size")
    from safeguards import inherit_reviews
    inherit_reviews(meta)
    top = meta["paste_y"]
    vertical = generated.height > im.height
    # Reject displaced or unrelated centres before restoring original pixels.
    ref = np.asarray(im.convert("L"), dtype=np.int16)
    patch = np.asarray(
        generated.crop((x, top, x + im.width, top+im.height)).convert("L"), dtype=np.int16
    )
    check_alignment(ref, patch, p, vertical)
    # Corresponding blocks, including isoluminant colour boundaries.
    for y in range(0, im.height, 256):
        for i in range(0, im.width, 256):
            r, b = min(im.width, i + 256), min(im.height, y + 256)
            a = im.crop((i, y, r, b))
            z = generated.crop((i+x, y+top, r+x, b+top))
            if a.tobytes() == z.tobytes():
                continue
            for channel in ("Cb", "Cr"):
                u, v = (
                    np.asarray(pic.convert("YCbCr").getchannel(channel), np.int16)
                    for pic in (a, z)
                )
                if np.ptp(u) >= 24 and np.max(abs(u - v)) >= 8:
                    print(f"chroma={channel} block={i},{y}")
                    check_alignment(u, v, p, vertical)
    generated.paste(im, (x, top))
    require_seams(generated, top if vertical else x, im.height if vertical else im.width, vertical)
    if meta.get("history"):
        expansion.history(generated,meta,FORMATS,require_seams)
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo()
    info.add_text("van_reviews",json.dumps(dict(review_reasons=sorted(args.review_reasons))))
    generated.save(dest, icc_profile=SRGB_BYTES, pnginfo=info)
    verify(dest, im, x, top)
    state="ready_for_grade" if target(generated.size,meta["ratio"])==generated.size else "next_canvas"
    return f"merged={args.output} status={state}"


def show_area(args, size, final, plan):
    from workflow import expansion_area
    report=expansion_area(size,final,args.format)
    # Previous tasks may contain the area of a different working canvas.
    plan.pop("alternative",None)
    plan.update(report)
    args.expansion_area=report
    print("expansion_area="+json.dumps(report),file=sys.stderr)
    if report["expansive"]:
        args.review_reasons.add("large_expansion")
        args.review=True
        alternative=report.get("alternative")
        peer=(f" {alternative['format']} would add {alternative['added_ratio']:.1%}."
              if alternative else "")
        print(f"WARNING large expansion adds {report['added_ratio']:.1%} of source area, "
              f"{report['generated_share']:.1%} of the final picture.{peer} "
              "Preserve the requested format and subject. A different ratio, "
              "a subject-safe crop or padding requires an explicit choice.",file=sys.stderr)


def outpaint(args, p, dest, im, ratio):
    require_seams = seam_guard(args)
    automatic = hasattr(args, "expansion_source")
    if automatic and args.expansion_source != digest(im):
        p.error("source changed before expansion")
    from workflow import preflight, task
    previous = getattr(args,"previous",None)
    if previous:
        from safeguards import inherit_reviews
        inherit_reviews(previous)
    settings = previous.get("task") if previous else getattr(args,"task",None)
    plan = previous.get("plan") if previous else None
    if settings and settings.get("narrow_bands") and not args.narrow_bands:
        p.error("resume this job with --narrow-bands")
    if not plan:
        plan = preflight(im.size,ratio,args)
    fw, fh = target(im.size, ratio)
    # Read old plans too. Never trust a saved review flag or use it to
    # change the target. Measure cumulative growth from the first frame.
    source_size=im.size
    if not previous:
        show_area(args, source_size, (fw,fh), plan)

    vertical = fh > im.height
    # Preserve explicit horizontal-canvas CLI refusal for already wide photos.
    # Smart framing and an explicit height request can extend them vertically.
    previous=getattr(args,"previous",None)
    if previous:
        for child,parent,px,py in expansion.chain(im,previous,FORMATS):
            v=child.height!=parent.height
            require_seams(child,py if v else px,parent.height if v else parent.width,v)
        show_area(args, parent.size, (fw,fh), plan)
        fraction=previous.get("fraction",.5)
        if type(fraction) not in (float,int) or not 0<=fraction<=1:
            p.error("invalid expansion fraction")
        name="top_frac" if vertical else "left_frac"
        setattr(args,name,fraction)
        args.explicit.add("--"+name.replace("_","-"))
    if automatic or previous:
        sizes=expansion.steps(im.height,fh) if vertical else expansion.steps(im.width,fw)
        if not sizes:
            p.error("already at final size")
        if vertical:
            args.target_height=sizes[0]
        else:
            args.target_width=sizes[0]
    if vertical and ratio >= 1 and not automatic and args.target_height is None:
        p.error("already wider than requested; use --target-height for vertical expansion")
    if fw <= im.width and not vertical:
        p.error("already at/above target ratio; use --mode frame")
    if vertical:
        if args.target_width is not None or "--left-frac" in args.explicit:
            p.error("use --target-height and --top-frac for vertical expansion")
        tw, th = fw, fh if args.target_height is None else args.target_height
        if not im.height < th <= fh:
            p.error("intermediate height outside expansion range")
    else:
        if args.target_height is not None or "--top-frac" in args.explicit:
            p.error("use --target-width and --left-frac for horizontal expansion")
        tw, th = fw if args.target_width is None else args.target_width, fh
        if not im.width < tw <= fw:
            p.error("intermediate width outside expansion range")
    canvas = Image.new("RGB", budget((tw, th)))
    mask = Image.new("L", canvas.size, 255)
    dw, dh = tw-im.width, th-im.height
    x = round(dw*args.left_frac) if "--left-frac" in args.explicit else dw//2
    top = round(dh*args.top_frac) if "--top-frac" in args.explicit else dh//2
    canvas.paste(im, (x, top))
    mask.paste(0, (x, top, x+im.width, top+im.height))
    out = dest
    canvas.save(out, icc_profile=SRGB_BYTES)
    verify(out, im, x, top)
    mask_path = out.with_name(out.stem + "_mask.png")
    mask.save(mask_path)
    prompt_path = out.with_name(out.stem + "_prompt.txt")
    meta_path = out.with_name(out.stem + "_meta.json")
    meta = dict(
        review_reasons=sorted(args.review_reasons),
        version=2,
        format=args.format,
        final_width=fw,
        sha256=digest(im),
        canvas_sha256=digest(canvas),
        canvas=list(canvas.size),
        original=list(im.size),
        paste_x=x,
        paste_y=top,
        left_px=x,
        right_px=dw-x,
        ratio=ratio,
    )
    if ratio < 1 or vertical:
        meta.update(version=3, top_px=top, bottom_px=dh-top, final_height=fh,
                    screen_size=args.screen_size)
    meta.update(task=settings or task(args), plan=plan, state="pending_generation",fraction=args.top_frac if vertical else args.left_frac,
                remaining=expansion.steps(th,fh) if vertical else expansion.steps(tw,fw),
                history=expansion.append(previous) if previous else [])
    prompt_path.write_text(prompt(meta), encoding="utf-8", newline="\n")
    meta_path.write_text(json.dumps(meta), encoding="utf-8", newline="\n")
    return (
        f"canvas={args.output} {canvas.size} mask={mask_path.name} prompt={prompt_path.name} meta={meta_path.name} "
        f"expand_px={dw+dh} left={x} right={dw-x} top={top} bottom={dh-top} "
        f"({100*(dw/im.width+dh/im.height):.0f}% {'taller' if vertical else 'wider'})"
    )
