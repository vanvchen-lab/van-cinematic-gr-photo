import workflow
import expansion
import numpy as np
import subject_colour
import sys
from PIL import Image
from photo_input import open_photo
from colour_io import check_alignment_metadata
from canvas import merge, outpaint
from colour_io import SRGB_BYTES, working_rgb
from framing import compose, composition_grid, letterbox, pad, safe_rect, straighten, strip_bars
from grading import grade
from pathlib import Path
from photo_config import (
    presentation_scale,
    rotate_delivery,
    DELIVERY_ROTATION_DEGREES,
    FORMATS,
    QUALITY,
)
from preview import preview_sheet, recommend
from protection import StartExpansion, protected_crop, restored_hints
from quality import tone_review
from safeguards import collecting, flag, inherit_reviews, budget, screen_ratio, staged, target, validate
from seams import seam_guard


def publish(args,p):
    # Output guard: never overwrite the input; existing outputs need opt-in.
    if args.choice_log and args.mode in ("frame","preview"):
        import hashlib
        try:
            with Path(args.input).open("rb") as stream:
                args.input_hash=hashlib.file_digest(stream,"sha256").hexdigest()
        except OSError as exc:
            p.error(str(exc))
    out_path = Path(args.output)
    if args.mode in ("merge", "outpaint-canvas") and out_path.suffix.lower() != ".png":
        out_path = out_path.with_suffix(".png")  # lossless: JPEG breaks zero-diff
        args.output = str(out_path)
    targets = [out_path]
    if args.mode == "outpaint-canvas":
        targets += [
            out_path.with_name(out_path.stem + "_mask.png"),
            out_path.with_name(out_path.stem + "_prompt.txt"),
            out_path.with_name(out_path.stem + "_meta.json"),
        ]
    in_path = Path(args.input)
    sources = [in_path] + ([args.generated, args.meta] if args.generated else [])
    if args.preferences:
        from preferences import feedback
        try:
            history=feedback(args.preferences)
            if args.choice_log:
                key=getattr(args,"input_hash",None)
                args.preference_overlap=any(r.get("sha256")==key for r in history)
                args.unverified_history=any(not r.get("sha256") for r in history)
        except (ValueError,OSError,RecursionError) as exc:
            p.error(f"invalid preferences: {exc}")
        sources.append(args.preferences)
    if args.previous_meta:
        sources.append(args.previous_meta)
    if args.seam_meta:
        sources.append(args.seam_meta)
    if args.subject_trimap:
        sources.append(args.subject_trimap)
    if args.focus_mask:
        sources.append(args.focus_mask)
    if args.depth_map and str(args.depth_map)!="auto":
        sources.append(args.depth_map)
    if args.subject_mask is not None and str(args.subject_mask)!="auto":
        sources.append(args.subject_mask)
    try:
        for src in sources:
            if not src.is_file():
                p.error(f"missing or invalid input file: {src}")
        for t in targets:
            if any(
                t.resolve() == src.resolve() or (t.exists() and t.samefile(src))
                for src in sources
            ):
                p.error(f"refusing to overwrite input: {t}")
            if t.is_symlink() or (t.exists() and (not args.overwrite or not t.is_file())):
                p.error(
                    f"unsafe or existing output: {t} (use --overwrite for regular files)"
                )
    except (OSError, RuntimeError) as exc:
        p.error(f"cannot validate input/output paths: {exc}")
    args.review_reasons = getattr(args,"review_reasons",set())
    try:
        with collecting(args.review_reasons), staged(targets, args.overwrite) as dest:
            message = render(args, p, dest)
    except StartExpansion:
        # The next transaction will commit the review reasons into expansion
        # metadata before publish emits result_json. Do not lose a pending
        # manual review if the crop conflict bypassed regular finalization.
        if getattr(args,"review",False) and not args.review_reasons:
            args.review_reasons.add("manual_review")
        try:
            args.task = workflow.task(args)
        except (ValueError, OSError) as exc:
            p.error(str(exc))
        original = args.output
        args.output = str(out_path.with_name(out_path.stem + "_outpaint.png"))
        args.mode = "outpaint-canvas"
        args.smart_crop = False
        args.requested = original
        return publish(args,p)
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        p.error(str(exc))
    state = {"frame":"completed", "preview":"preview", "outpaint-canvas":"pending_generation"}.get(args.mode)
    if args.mode=="merge":
        state = message.rsplit("status=",1)[1]
    if state=="pending_generation":
        print(f"status=outpaint-canvas pending_generation=1 requested={getattr(args,'requested',args.output)}",file=sys.stderr)
    if getattr(args,"review",False) and not args.review_reasons:
        args.review_reasons.add("manual_review")
    workflow.event(state, format=args.format, screen_size=args.screen_size,
                   review_reasons=sorted(args.review_reasons),
                   mask_source=getattr(args,"mask_source",None), preference_overlap=getattr(args,"preference_overlap",False),
                   unverified_history=getattr(args,"unverified_history",False),
                   input_sha256=getattr(args,"input_hash",None), path=str(out_path), files=list(map(str,targets)),
                   recipe=args.recipe if args.mode=="frame" else None,
                   seam_severity=getattr(args,"seam_severity",None),
                   expansion_area=getattr(args,"expansion_area",None),
                   review=bool(args.review_reasons))
    print(message)
    return 0


def render(args, p, dest):
    require_seams = seam_guard(args)
    with open_photo(args.input) as raw:
        budget(raw.size)
        if args.seam_meta or args.previous_meta:
            import json
            inherit_reviews(json.loads(raw.info.get("van_reviews","{}")))
        exif = raw.getexif().get(274, 1)
        im = working_rgb(raw, p)
    if args.mode in ("frame","preview") and not args.seam_meta:
        from corner_hint import corners
        for box in corners(im):
            flag("possible_watermark")
            print(f"possible_watermark={box} space=exif_corrected review_only=1",file=sys.stderr)
    hint = "landscape" if im.width >= im.height else "portrait"
    if im.height > im.width:
        # Advisory only. JPEG ringing at the inner edge must not hide side bars.
        grey = np.asarray(im.convert("L"))
        n = max(1, im.width // 25)
        sides = (grey[:, :n], grey[:, -n:])
        if (
            all(np.percentile(side, 95) <= QUALITY["bar_threshold"] and side.std() < QUALITY["bar_std"] for side in sides)
            and np.percentile(grey, 85) > QUALITY["scene_threshold"]
        ):
            hint = "possible-phone"
    print(f"EXIF={exif} orientation={hint} size={im.size}", file=sys.stderr)
    if hint != "landscape":
        print(
            "Check sideways content before cropping or rotating again.", file=sys.stderr
        )
    if args.strip_bars or args.photo_rect:
        im = strip_bars(im, rect=args.photo_rect)
    if args.straighten:
        im, tilt = straighten(im, args.straighten)
        print(f"straighten tilt={tilt:.2f}deg size={im.size}")
    if getattr(args,"auto_frame_corrected",False) and args.mode in ("frame","preview"):
        args.auto_frame = "portrait" if im.height > im.width else "landscape"
        args.format = "portrait195" if args.auto_frame == "portrait" else "xpan"
        print(f"auto_frame_source={args.auto_frame} space=corrected",file=sys.stderr)
        if args.auto_frame == "portrait" and args.presentation == "phone":
            p.error("portrait formats cannot use --presentation phone")
        if args.width and round(args.width / FORMATS[args.format]["ratio"]) < 1:
            p.error("width produces zero height")
    ratio = screen_ratio(args.screen_size, FORMATS[args.format]["ratio"])

    if args.mode == "merge":
        return merge(args, p, dest, im, ratio)
    if (args.mode in ("frame","preview") and args.classic and
            args.fit=="crop" and not args.smart_crop and not args.seam_meta):
        flag("classic_unlocked")
        print("WARNING classic crop has no automatic subject locks. "
              "Review faces, hands and edges before delivery.",file=sys.stderr)
    rect = None
    subject_mask = None
    if args.subject_mask is not None and args.mode in ("frame","preview"):
        subject_mask = subject_colour.load_mask(im,args.subject_mask)
        args.mask_source = subject_mask.info.get("van_mask_source",
            "auto" if str(args.subject_mask)=="auto" else "manual")
        if subject_mask.info.get("review"):
            flag("subject_mask")
        if args.gray_point or args.colour_point:
            subject_mask=subject_colour.refine(im,subject_mask,args.gray_point,args.colour_point)
        if args.subject_trimap:
            subject_mask=subject_colour.constrain(subject_mask,args.subject_trimap)
    depth_map = None
    if args.depth_map and str(args.depth_map)!="auto":
        with Image.open(args.depth_map) as depth:
            if depth.format!="PNG" or depth.mode!="L" or depth.size!=im.size:
                p.error("expected corrected L PNG depth map")
            depth.verify()
        with Image.open(args.depth_map) as depth:
            check_alignment_metadata(depth)
            # A same-ratio crop returns the input object. Decode before close.
            depth.load()
            depth_map=depth
    face_hints=skin_hints=()
    if args.smart_crop:
        rect = protected_crop(args, p, im, ratio, subject_mask)
        face_hints=getattr(args,"face_hints",())
        skin_hints=getattr(args,"skin_hints",())
        if getattr(args,"auto_frame",None):
            ratio = FORMATS[args.format]["ratio"]
    tile_width = args.width
    if args.mode=="preview" and args.studio and not getattr(args,"full_preview",False):
        available=rect[2]-rect[0] if rect else im.width
        if args.width>available:
            p.error("--width would upscale crop")
        if (args.width or available)>440:
            tile_width=440
    if subject_mask is not None:
        subject_mask,_ = compose(subject_mask,ratio,args.fit,args.width,args.focal_y,args.focal_x,rect)
        subject_colour.validate_mask(subject_mask,subject_mask.size)
    if depth_map is not None:
        depth_map,_ = compose(depth_map,ratio,args.fit,args.width,args.focal_y,args.focal_x,rect)
    focus_mask = None
    if args.focus_mask:
        with Image.open(args.focus_mask) as mask:
            if mask.format != "PNG" or mask.mode != "L" or mask.size != im.size:
                p.error("expected L PNG matching corrected image before crop")
            check_alignment_metadata(mask)
            if str(args.depth_map)=="auto":
                from optics import estimate
                raw_depth = estimate(im,mask)
                depth_map,_ = compose(raw_depth,ratio,args.fit,args.width,args.focal_y,args.focal_x,rect)
                lock,_ = compose(mask,ratio,args.fit,args.width,args.focal_y,args.focal_x,rect)
                depth_map.paste(128,(0,0,*depth_map.size),lock.point(lambda x:255 if x==255 else 0))
            else:
                focus_mask, _ = compose(mask,ratio,args.fit,args.width,args.focal_y,args.focal_x,rect)
            if focus_mask is not None and focus_mask.getextrema() != (0,255):
                p.error("focus mask must contain black background and white subject")
    if args.mode == "preview":
        if args.recipe == "selective" and subject_mask is None:
            framed, _ = compose(im,ratio,args.fit,args.width,args.focal_y,args.focal_x,rect)
            subject_mask = subject_colour.load_mask(framed,"auto")
        print(
            "Preview shows content only, without presentation rotation or matte.",
            file=sys.stderr,
        )
        sheet = preview_sheet(
            im,
            ratio,
            args.focal_y,
            args.focal_x,
            strength=args.strength, auto_strength=args.auto_strength,
            grain=args.grain,
            vignette=args.vignette,
            hdf=args.hdf,
            drc=args.drc,
            clarity=args.clarity,
            fit=args.fit,
            width=tile_width, trial_width=args.width,
            grid=args.grid or "thirds",
            preferences=args.preferences, rect=rect, face_hints=face_hints, skin_hints=skin_hints, legacy=args.legacy, original_gamut=args.original_gamut, rich=args.rich, finish=args.finish, depth_map=depth_map, focus_mask=focus_mask, subject_mask=subject_mask, subject_original=args.subject_original, subject_style=args.subject_style,
        )
        for key in ("mask_review","tone_review"):
            if sheet.info.get(key):
                flag(key)
        sheet.save(dest, icc_profile=SRGB_BYTES, quality=95, subsampling=0)
        return f"saved={args.output} size={sheet.size} recipes={sheet.info['recipes']}"
    if args.mode == "outpaint-canvas":
        return outpaint(args, p, dest, im, ratio)
    content, box = compose(
        im, ratio, args.fit, args.width, args.focal_y, args.focal_x, rect
    )
    if args.seam_meta:
        m = expansion.read(args.seam_meta)
        inherit_reviews(m)
        pw, ph = content.size
        if (not isinstance(m, dict) or m.get("canvas") != list(im.size)
                or m.get("ratio") != ratio or m.get("screen_size") != args.screen_size or args.fit != "crop"
                or target(im.size, ratio) != im.size):
            p.error("seam check requires matching full final canvas")
        coords = [m.get(k) for k in ("paste_x", "paste_y", "right_px", "bottom_px")]
        if m.get("version") == 2:
            coords[3] = 0
        if any(type(n) is not int or n < 0 for n in coords):
            p.error("invalid seam coordinates")
        x, y, right, bottom = coords
        if x+right >= im.width or y+bottom >= im.height:
            p.error("invalid original bounds")
        # Bind the seam positions to the lossless restored centre, before grading.
        original = im.crop((x, y, im.width-right, im.height-bottom))
        validate(m, original, im, args.format, FORMATS)
        del original
        vertical = bool(y or bottom)
        scale = ph/im.height if vertical else pw/im.width
        start = round((y if vertical else x)*scale)
        end = (ph if vertical else pw)-round((bottom if vertical else right)*scale)
        if (start >= end or (start == 0 and (x or y))
                or (end == (ph if vertical else pw) and (bottom or right))):
            p.error("invalid seam span")
    context=im if args.fit=="crop" and im.size!=content.size else None
    if args.seam_meta:
        dx=dy=0
        for _,context,left,top in expansion.chain(im,m,FORMATS):
            dx+=left
            dy+=top
        job=m.get("task")
        if (isinstance(job,dict) and job.get("protect_source") is True and
                not (args.legacy or args.original_gamut) and
                args.recipe not in ("selective","standard")):
            face_hints,skin_hints=restored_hints(context,(dx,dy),im.size)
    selection = {}
    if args.recipe == "auto":
        scores = recommend(content,context,
                           selection,subject_mask,face_hints=face_hints, skin_hints=skin_hints,preferences=args.preferences,auto_strength=args.auto_strength,subject_style=args.subject_style,strength=args.strength,grain_scale=args.grain,
                           vignette=args.vignette,rich=args.rich,finish=args.finish,legacy=args.legacy,
                           original_gamut=args.original_gamut,hdf=args.hdf,drc=args.drc,
                           clarity=args.clarity,depth_map=depth_map, focus_mask=focus_mask)
        subject_mask = selection.get("mask",subject_mask)
        if subject_mask is not None and subject_mask.info.get("review"):
            flag("subject_mask")
        args.recipe = next(iter(scores))
        args.strength = selection.get("strength",args.strength)
        args.grain = selection.get("grain_scale",args.grain)
    if args.subject_original and args.recipe != "selective":
        p.error("--subject-original requires a selected person, specify --subject-mask")
    if args.recipe=="selective":
        ignored_effects = sorted(args.explicit.intersection(
            {"--auto-strength","--rich","--finish","--focus-mask","--depth-map","--strength","--grain","--vignette",
             "--hdf","--drc","--clarity","--legacy","--original-gamut"}))
        if ignored_effects:
            print("WARNING selective ignores", *ignored_effects, file=sys.stderr)
        if subject_mask is None:
            subject_mask = subject_colour.load_mask(content,"auto")
            if subject_mask.info.get("review"):
                flag("subject_mask")
        print("selective: neutral background, grade effects bypassed. Use PNG for exact pixels.",file=sys.stderr)
    if args.seam_meta and (focus_mask is not None or depth_map is not None):
        require_seams(content, start, end-start, vertical)
    body_status = None
    if (args.recipe=="film_grit" and not (args.legacy or args.original_gamut)
            and not skin_hints and not args.seam_meta and not args.smart_crop):
        from protection import print_body_hints
        skin_hints,body_status=print_body_hints(content,selection)
        if not body_status or selection.get("print_hand_unavailable"):
            flag("body_hand_unavailable")
    report = {}
    graded = grade(
        content,
        args.recipe,
        args.strength,
        args.grain,
        face_hints=face_hints, skin_hints=skin_hints, report=report,
        vignette=args.vignette,
        hdf=args.hdf,
        drc=args.drc,
        clarity=args.clarity, legacy=args.legacy, original_gamut=args.original_gamut, rich=args.rich, finish=args.finish, depth_map=depth_map, focus_mask=focus_mask, subject_mask=subject_mask, subject_original=args.subject_original, subject_style=args.subject_style,
    )
    if body_status is not None:
        report["body_detector_available"]=body_status
    if tone_review(content, graded, args.recipe, report=report,
                   bodies=selection.get("review_bodies",())):
        flag("tone_review")
    content = graded
    del graded
    pw, ph = content.size
    if ratio < 1:
        print(f"safe_ltrb={safe_rect(box)}")
    if args.seam_meta:
        print(f"graded_seam_axis={'y' if vertical else 'x'} span={(start,end)}")
        reduced=scale<.60
        if reduced:
            require_seams(im,y if vertical else x,m["original"][int(vertical)],vertical)
            if m.get("history"):
                expansion.history(im,m,FORMATS,require_seams)
        def check_scaled(image,begin,span,axis):
            require_seams(image,begin,span,axis,native_verified=reduced)
        check_scaled(content, start, end-start, vertical)
        if m.get("history"):
            expansion.history(im,m,FORMATS,check_scaled,graded=content)
    content = pad(content, box, 14 if FORMATS[args.format]["matte"] else 0)
    if args.grid and args.grid != "none":
        content = composition_grid(content, args.grid)
    out_im = letterbox(content, args.format, presentation_scale(args))
    l = (out_im.width - pw) // 2
    t = (out_im.height - ph) // 2
    r, b = out_im.width - pw - l, out_im.height - ph - t
    # Presentation selects matte thickness. Explicit orientation wins.
    deliver_rotate = rotate_delivery(args)
    if deliver_rotate:
        l, t, r, b = b, l, t, r
        out_im = out_im.rotate(-DELIVERY_ROTATION_DEGREES, expand=True)  # landscape top -> portrait right
    out_im.save(dest, icc_profile=SRGB_BYTES, quality=95, subsampling=0)
    return (
        f"saved={args.output} size={out_im.size} photo_ratio={pw/ph:.6f} canvas_ratio={box[0]/box[1]:.6f} "
        f"margins_ltrb={(l,t,r,b)} photo_rect={(l,t,out_im.width-r,out_im.height-b)} "
        f"format={args.format} recipe={args.recipe} deliver_rotate={'yes' if deliver_rotate else 'no'}"
    )
