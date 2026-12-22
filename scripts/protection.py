import json
import sys
from PIL import Image
from colour_io import check_alignment_metadata
from photo_config import PROTECTION
from safeguards import digest


class StartExpansion(Exception):
    """Leave the frame transaction before publishing the expansion kit."""


def protected_crop(args, p, im, ratio, subject_mask):
    import vision

    for left, top, right, bottom in args.subject_rect:
        if not (0 <= left < right <= im.width and 0 <= top < bottom <= im.height):
            p.error("invalid --subject-rect for corrected input")
    detected = vision.detect(im)
    regions = vision.protected(detected, args.require_protection)
    faces = [box for k,res in detected.items() if k in ("face","yunet") for box in res.boxes]
    cues = [cue for res in detected.values() for cue in res.cues]
    direction = args.look_direction
    # Overlapping face detectors frequently report the same subject.
    if direction is None and len(cues)==1 and faces and all(
            max(l,faces[0][0])<min(r,faces[0][2]) and max(t,faces[0][1])<min(b,faces[0][3])
            for l,t,r,b in faces):
        direction = cues[0][0]
    if direction=="neutral":
        direction = None
    from matching import person_area
    bodies,props,objects = [],[],[]
    try:
        person_area(im, boxes=bodies, props=props, objects=objects if args.studio else None)
    except (ImportError, OSError, RuntimeError) as exc:
        if args.require_protection:
            p.error(f"body detector required: {exc}")
        print(f"WARNING body detector unavailable: {exc}", file=sys.stderr)
    if args.studio and (faces or bodies) and subject_mask is None and not args.focus_mask:
        import subject_colour
        try:
            silhouette = subject_colour.load_mask(im,"auto")
        except ValueError as exc:
            print("WARNING silhouette review:",exc,file=sys.stderr)
            args.review=True
        else:
            box=silhouette.point(lambda x:255 if x>=96 else 0).getbbox()
            if box:
                if silhouette.info.get("review"):
                    args.review=True
                regions.append(box)
                print(f"silhouette_lock={box}",file=sys.stderr)
    if bodies:
        regions.append((min(b[0] for b in bodies),min(b[1] for b in bodies),
                        max(b[2] for b in bodies),max(b[3] for b in bodies)))
        l,t,r,b=regions[-1]
        gap=max(1,round(.018*(b-t)))
        regions[-1]=(max(0,l-gap),max(0,t-gap),min(im.width,r+gap),min(im.height,b+gap))
        print(f"body_union={regions[-1]}", file=sys.stderr)
    if objects and not (bodies or args.subject_rect or subject_mask or args.focal_rect):
        regions.extend(objects)
        for obj in objects:
            print(f"object_lock={obj}",file=sys.stderr)
    if props:
        for l,t,r,b in props:
            pad=max(2,round(.025*min(r-l,b-t)))
            regions.append((max(0,l-pad),max(0,t-pad),min(im.width,r+pad),min(im.height,b+pad)))
        print(f"attached={len(props)}",file=sys.stderr)
    regions.extend(args.subject_rect)
    if args.focus_mask:
        with Image.open(args.focus_mask) as lock:
            if lock.mode!="L" or lock.format!="PNG" or lock.size!=im.size or lock.getextrema()!=(0,255):
                p.error("focus mask needs corrected L PNG subject lock")
            check_alignment_metadata(lock)
            regions.append(lock.point(lambda v:255 if v>=128 else 0).getbbox())
    if subject_mask is not None:
        regions.append(subject_mask.point(lambda v: 255 if v>=128 else 0).getbbox())
    # An upper skyline feature may carry little global saliency.
    # Preserve the tip and reassess the foreground with the new cut.
    if (args.studio and not (regions or args.focal_rect or args.focus_mask)
            and im.width < im.height*ratio and ratio>=1):
        from skyline import crown
        peak=crown(im)
        if peak:
            regions.append(peak)
            print(f"skyline_lock={peak}",file=sys.stderr)
    layers=None
    if args.depth_compose:
        from optics import relative_depth
        layers=relative_depth(im)
    try:
        composition = {}
        rect = vision.choose(im, ratio, regions, args.focal_rect, report=composition,
                             faces=faces,direction=direction,layers=layers,eyes=[y for _,y in cues])
        composition.update(look=direction,eye_count=len(cues))
        print("composition=" + json.dumps(composition), file=sys.stderr)
        # A lone face/hand proposal cannot establish the full extent
        # of a subject. Check the wider scene even when such a box fits.
        if args.studio and not (bodies or objects or args.focal_rect or args.subject_rect or subject_mask or args.focus_mask):
            reason=vision.structure_risk(im,rect,composition)
            if reason:
                print("structure_lock="+reason,file=sys.stderr)
                regions.append((0,0,im.width,im.height))
                raise vision.CropConflict("unresolved scene structure")
    except vision.CropConflict:
        # Grow along the missing dimension. Avoid the edge occupied by a
        # person when the opposite edge is free.
        axis = int(im.width > im.height * ratio)
        length = im.size[axis]
        if not regions:
            regions.append((0,0,im.width,im.height))
        near = min(b[axis] for b in regions) < PROTECTION["edge_fraction"] * length
        far = max(b[axis+2] for b in regions) > (1 - PROTECTION["edge_fraction"]) * length
        if near != far:
            option = "top_frac" if axis else "left_frac"
            setattr(args,option,float(far))
            args.explicit.add("--"+option.replace("_","-"))
        args.expansion_source = digest(im)
        raise StartExpansion from None
    except ValueError as exc:
        p.error(str(exc))
    l,t,r,b = rect
    if any(x<l or y<t or u>r or v>b for x,y,u,v in regions):
        args.expansion_source = digest(im)
        raise StartExpansion
    args.review = getattr(args,"review",False) or bool(composition.get("review"))
    print(f"smart_crop={rect} protected={len(regions)}", file=sys.stderr)
    return rect
