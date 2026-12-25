import json
import sys
from PIL import Image
from colour_io import check_alignment_metadata
from photo_config import PROTECTION, FORMATS
from safeguards import digest


class StartExpansion(Exception):
    """Leave the frame transaction before publishing the expansion kit."""


def compare_frames(im, group, regions, focal, cues, check_structure, width=0):
    """Compare existing formats in one orientation with the same locks."""
    import vision
    names = {"landscape":("univisium","xpan"),
             "portrait":("portrait195","portrait20")}[group]
    rows = {}
    for key in names:
        ratio=FORMATS[key]["ratio"]
        area=min(im.width/(im.height*ratio),im.height*ratio/im.width)
        report={}
        try:
            rect=vision.choose(im,ratio,regions,focal,report=report,**cues)
            reason=vision.structure_risk(im,rect,report) if check_structure else None
        except vision.CropConflict:
            reason="protected"
        if reason:
            # Both formats may require expansion; minimize generated area.
            rows[key]=dict(expand=True,reason=reason,score=round(area-2,5))
            continue
        if width and width>rect[2]-rect[0]:
            rows[key]=dict(expand=False,reason="would_upscale",score=-4.)
            continue
        peak=max(report["cut_risk"])
        risks=report["reasons"]
        # A frame with fewer pixels may be preferable if it keeps a clear
        # subject, clean borders and an intentional separation of layers.
        score=(.63*report["retained"]+.37*area-.055*min(peak,3)
               -.12*("layer" in risks)-.14*("tight" in risks)
               -.20*("focal" in risks)+.025*report.get("symmetry",0))
        rows[key]=dict(expand=False,rect=rect,score=round(score,5),
                       retained=report["retained"],peak=peak,reasons=risks)
    # For a shorter crop contained in the taller one, measure the
    # attention density of just the strips that would be discarded.
    # Empty sky and pavement can dilute a horizontal sequence. Never
    # reward cutting a layer, grazing a face or magnifying a blank frame.
    if group=="landscape" and im.width < 2*im.height:
        tall,wide=rows["univisium"],rows["xpan"]
        if ("rect" in tall and "rect" in wide and not wide["reasons"]
                and wide["peak"]<=tall["peak"]+.25 and wide["peak"]>0):
            t,b=tall["rect"][1::2]
            y,z=wide["rect"][1::2]
            overlap=max(0,min(b,z)-max(t,y))
            if overlap>=.96*(z-y):
                removed=1-(z-y)/max(1,b-t)
                lost=max(0,1-wide["retained"]/max(1e-6,tall["retained"]))
                quiet=max(0,1-lost/max(.001,removed))
                gain=.24*quiet*min(1,removed/.22)*min(1,wide["retained"]/.70)
                wide.update(quiet_margin=round(quiet,4),score=round(wide["score"]+gain,5))
    valid=[key for key in rows if rows[key].get("reason")!="would_upscale"]
    if not valid:
        raise ValueError("--width would upscale all auto-frame crops")
    return max(valid,key=lambda k:rows[k]["score"]),rows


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
        body_index=len(regions)
        regions.append((min(b[0] for b in bodies),min(b[1] for b in bodies),
                        max(b[2] for b in bodies),max(b[3] for b in bodies)))
        body_rect=regions[-1]
        l,t,r,b=body_rect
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
    group=getattr(args,"auto_frame",None)
    crown_ratio=FORMATS["xpan"]["ratio"] if group=="landscape" else ratio
    if (args.studio and not (regions or args.focal_rect or args.focus_mask)
            and im.width < im.height*crown_ratio and crown_ratio>=1):
        from skyline import crown
        peak=crown(im)
        if peak:
            regions.append(peak)
            print(f"skyline_lock={peak}",file=sys.stderr)
    layers=None
    if args.depth_compose:
        from optics import relative_depth
        layers=relative_depth(im)
    check_structure=args.studio and not (bodies or objects or args.focal_rect or args.subject_rect or subject_mask or args.focus_mask)
    if group:
        params=dict(faces=faces,direction=direction,layers=layers,eyes=[y for _,y in cues])
        args.format,rows=compare_frames(im,group,regions,args.focal_rect,params,check_structure,args.width)
        # Only the extra YOLOX buffer is negotiable. Keep every independent
        # lock, including the full silhouette, hands and user rectangles.
        if bodies and all(row.get("expand") for row in rows.values()):
            tight=regions.copy()
            tight[body_index]=body_rect
            selected,retry=compare_frames(im,group,tight,args.focal_rect,params,check_structure,args.width)
            if "rect" in retry[selected]:
                regions=tight
                args.format,rows=selected,retry
                args.review=True
                from safeguards import flag
                flag("tight_body_fit")
                print(f"tight_body_fit={body_rect} review=1",file=sys.stderr)
        ratio=FORMATS[args.format]["ratio"]
        print("frame_choice="+json.dumps(dict(selected=args.format,candidates=rows)),file=sys.stderr)
    try:
        composition = {}
        rect = vision.choose(im, ratio, regions, args.focal_rect, report=composition,
                             faces=faces,direction=direction,layers=layers,eyes=[y for _,y in cues])
        composition.update(look=direction,eye_count=len(cues))
        print("composition=" + json.dumps(composition), file=sys.stderr)
        # A lone face/hand proposal cannot establish the full extent
        # of a subject. Check the wider scene even when such a box fits.
        if check_structure:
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
    if args.review:
        from safeguards import flag
        flag("composition")
    args.face_hints,args.skin_hints=colour_hints(detected,bodies,rect)
    print(f"smart_crop={rect} protected={len(regions)}", file=sys.stderr)
    return rect


def colour_hints(detected,bodies,rect):
    """Map original unpadded evidence into an arbitrary crop or extension."""
    l,t,r,b=rect
    def relative(boxes):
        return tuple(((x-l)/(r-l),(y-t)/(b-t),(u-l)/(r-l),(v-t)/(b-t))
                     for x,y,u,v in boxes)
    faces=relative(box for res in detected.values() for box in getattr(res,"raw_faces",()))
    # YOLOX supplies many overlapping boxes. Only collapse near-duplicates
    # for the colour mask, never for the conservative composition lock.
    from matching import _box_iou
    ordered=sorted(bodies,key=lambda a:(a[2]-a[0])*(a[3]-a[1]),reverse=True)
    kept=[]
    for box in ordered:
        x,y,u,v=box
        # Containment is not duplication. Preserve the smaller person
        # behind a foreground figure and their independent edge falloff.
        if x<r and y<b and u>l and v>t and x<u and y<v and not any(
                _box_iou(box,other)>.55 for other in kept):
            kept.append(box)
    return faces,relative(kept)+relative(getattr(detected.get("hand"),"boxes",()))


def restored_hints(original, origin, size):
    """Re-establish studio protection on the losslessly verified original."""
    import vision
    from matching import person_area
    detected=vision.detect(original)
    vision.protected(detected,True)
    bodies=[]
    try:
        person_area(original,boxes=bodies)
    except (ImportError, OSError, RuntimeError) as exc:
        raise ValueError(f"body detector required for studio recovery: {exc}") from exc
    x,y=origin
    rect=(-x,-y,size[0]-x,size[1]-y)
    faces,skin=colour_hints(detected,bodies,rect)
    print(f"restored_protection=1 faces={len(faces)} body_hand={len(skin)}",file=sys.stderr)
    return faces,skin


def print_body_hints(content, selection):
    """Reuse auto detections or collect body evidence on the final crop.

    Return normalized coordinates only. A back or an arm is not a face.
    A broken optional detector must not turn a manual grade into a crash.
    """
    from matching import person_area
    available=True
    boxes=selection.get("review_bodies")
    if boxes is None:
        boxes=[]
        try:
            person_area(content,boxes=boxes)
        except (ImportError,OSError,RuntimeError) as exc:
            print(f"WARNING film body detector unavailable: {exc}",file=sys.stderr)
            boxes=[]
            available=False
    _,hints=colour_hints({},boxes,(0,0,*content.size))
    # A hand may be the only person evidence. Never scan a generated
    # canvas here or promote a hand to a face. Keep body evidence when
    # the optional hand model cannot load.
    import vision
    try:
        hands=list(vision.infer(content,"hand"))
    except (ImportError,OSError,RuntimeError,ValueError) as exc:
        print(f"WARNING film hand detector unavailable: {exc}",file=sys.stderr)
        selection["print_hand_unavailable"]=True
        hands=[]
    w,h=content.size
    for l,t,r,b in hands:
        if max(l,0)<min(r,w) and max(t,0)<min(b,h):
            dx,dy=(r-l)*.15,(b-t)*.15
            hints+=((max(0,l-dx)/w,max(0,t-dy)/h,min(w,r+dx)/w,min(h,b+dy)/h),)
    return hints,available
