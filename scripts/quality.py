import json
import numpy as np
import sys
from PIL import Image, ImageFilter
from decision import assess, clipped_tiles, resized_trial, selective_scores
from photo_config import QUALITY


def film_review(source, rendered, people):
    """Assess the print before padding. Report skin evidence separately.

    A matching colour inside a person proposal is a review sample, never
    proof of identity or a reason to count an additional detected face.
    """
    from stock_response import print_context
    from grading import film_support, film_warm_body
    a,b=(np.asarray(x,np.float32) for x in (source,rendered))
    y,z=(np.asarray(x.convert("L"),np.float32) for x in (source,rendered))
    latitude,cool=print_context(a)
    kind="cool_mix" if cool>=.4 else ("bright" if latitude>=.25 else "low")
    data=dict(print_light=kind,body_assessed=False,body_samples=0)
    risks=[]
    roi=np.zeros(y.shape,bool)
    for l,t,r,v in people:
        roi[max(0,int(t)):max(0,int(np.ceil(v))),max(0,int(l)):max(0,int(np.ceil(r)))]=True
    if roi.any():
        warm=np.maximum(film_support(a/255.,None),film_warm_body(a/255.))
        valid=roi & (warm>.54) & (y>28) & (y<226)
        data["body_samples"]=int(valid.sum())
        if valid.sum()>=max(32,.001*y.size):
            # Median change in channel spread ignores the brightness shift.
            shift=float(np.median(np.ptp(b[valid]-a[valid],axis=1)))
            drop=float(np.median(y[valid]-z[valid]))
            data.update(body_assessed=True,body_dye=round(shift,2),body_drop=round(drop,2))
            if shift>=QUALITY["print_body_dye"] or drop>=QUALITY["print_body_drop"]:
                risks.append("body_colour")
        else:
            risks.append("body_unassessed")
    # Check structural contrast on a small scale above the grain scale.
    # A positive source step that disappeared in print deserves a closer look.
    def broad(x):
        return np.asarray(x.convert("L").filter(ImageFilter.GaussianBlur(1.65)),np.float32)
    u,v=broad(source),broad(rendered)
    faded_count=total=0
    for original,printed in ((u,v),(u.T,v.T)):
        du,dv=(x[:,5:]-x[:,:-5] for x in (original,printed))
        shadow=(original[:,5:]<96)&(original[:,:-5]<96)&(np.abs(du)>9.)
        total+=int(shadow.sum())
        faded_count+=int((np.sign(du[shadow])*dv[shadow] < .35*np.abs(du[shadow])).sum())
    if total>=max(64,.003*y.size):
        faded=faded_count/total
        data["shadow_faded"]=round(faded,4)
        if faded>QUALITY["print_shadow_faded"]:
            risks.append("shadow_structure")
    white=(y>=153)&(y<=238)&(np.ptp(a,axis=2)<48)
    if white.sum()>=max(32,.008*y.size):
        loss=float(np.median(y[white]-z[white]))
        data["paper_drop"]=round(loss,2)
        if loss>QUALITY["print_white_drop"]:
            risks.append("diffuse_white")
    return data,risks


def _regional_review(source, graded, name, report, bodies):
    """Evaluate the actual finished pixels before adding bars, without redetection."""
    probe,faces=resized_trial(source,report["faces"],{},512)
    rendered=graded if graded.size==probe.size else graded.resize(probe.size,Image.Resampling.LANCZOS)
    people=[tuple(c*probe.size[i%2]/source.size[i%2] for i,c in enumerate(box))
            for box in bodies]
    people.extend(tuple(c*probe.size[i%2] for i,c in enumerate(box))
                  for box in report["skin_hints"])
    values={"faces":len(faces), "face_assessed":bool(len(faces))}
    limits={"skin":4.}
    if name=="selective":
        # A hand-painted matte can deliberately exclude a second face. Only
        # assess colour on selected faces. Outside the feather, check for
        # residual chroma instead of penalising the intended loss of colour.
        matte=report["matte"].resize(probe.size,Image.Resampling.BOX)
        coverage=np.asarray(matte)
        selected=[]
        for x,y,r,t in faces:
            dx,dy=(r-x)//6,(t-y)//6
            core=(x+dx,y+dy,r-dx,t-dy)
            if (coverage[core[1]:core[3],core[0]:core[2]]>160).mean()>=.75:
                selected.append(core)
        metrics=selective_scores(probe,rendered,matte,selected)
        outside=np.asarray(matte.filter(ImageFilter.MaxFilter(7)))==0
        span=np.ptp(np.asarray(rendered),axis=2)[outside]
        values["selected_faces"]=len(selected)
        metrics["background_chroma"]=float(np.percentile(span,99.5)) if span.size else 0.
        values["background_chroma"]=round(metrics["background_chroma"],4) if span.size else None
        limits["background_chroma"]=6.
    else:
        metrics=assess(probe,rendered,faces,rich=report["rich"],bodies=people,matte=report.get("matte"))
        limits.update(sky=3.,foliage=3., face_highlight=QUALITY["face_highlight_change"])
        values.update({k:round(float(metrics[k]),4) for k in
                       ("face_highlight","sky_hue","mean_drop","daylight_drop","green_guard")})
        if name!="film_grit":
            # Film Grit has its own density, mixed-light and sky checks below.
            limits.update(daylight_drop=QUALITY["daylight_drop_percent"],
                          sky_hue=QUALITY["sky_hue_degrees"])
    keys=("skin","face_dim","face_shift","sky","sky_area","sky_gain",
          "foliage","foliage_area","foliage_gain")
    values.update({k:round(float(metrics[k]),4) for k in keys})
    risks=[k for k,limit in limits.items() if metrics[k]>=limit]
    if name=="film_grit":
        data,alerts=film_review(probe,rendered,people)
        if "film_portrait" in report:
            values["film_portrait"]=report["film_portrait"]
            values["body_hand_regions"]=report.get("body_hand_regions",0)
            if report["film_portrait"]=="body_only" and len(faces) and not values["body_hand_regions"]:
                risks.append("no_body_hand_support")
        values.update(data)
        risks.extend(alerts)
        if report.get("body_detector_available") is False:
            risks.append("body_detector_unavailable")
        if report.get("face_detector_available") is False and not len(faces):
            risks.append("face_detector_unavailable")
        if values["print_light"]=="cool_mix":
            if metrics["mean_drop"]>=QUALITY["print_cool_drop_percent"]:
                risks.append("cool_print_density")
        elif metrics["daylight_drop"]>=QUALITY["print_drop_percent"]:
            risks.append("print_density")
        if metrics["sky_hue"]>=QUALITY["print_sky_degrees"]:
            risks.append("print_sky")
    print("colour_regions="+json.dumps(values),file=sys.stderr)
    if not len(faces) and (people or name in ("canon_portrait","portrait")):
        risks.append("face_unassessed")
    if risks:
        print(f"WARNING colour recipe={name} check={','.join(risks)}",file=sys.stderr)
    return bool(risks)


def tone_review(source, graded, name, *, report=None, bodies=()):
    """Report extra near-black or near-white area, excluding all padding."""
    def counts(image):
        hist = image.convert("L").histogram()
        return sum(hist[:QUALITY["shadow_stop"]]), sum(hist[QUALITY["highlight_start"]:])
    before, after = counts(source), counts(graded)
    total = source.width * source.height
    review = _regional_review(source, graded, name, report, bodies) if report else False
    for label, old, new in zip(("shadow", "highlight"), before, after):
        if (new - old) * 100 >= total * QUALITY["tone_growth_percent"]:
            review = True
            print(f"WARNING tone={label} recipe={name} before={old/total:.2%} "
                  f"after={new/total:.2%} manual review", file=sys.stderr)
    lum,channel = clipped_tiles(source,graded)
    if lum >= QUALITY["local_tone"] or channel >= QUALITY["local_channel"]:
        review = True
        print(f"WARNING local_clip recipe={name} tone={lum:.2%} channel={channel:.2%}",file=sys.stderr)
    return review


def verify(path, im, x, top=0):
    count = maximum = 0
    with Image.open(path) as saved:
        if saved.mode != "RGB" or "transparency" in saved.info:
            raise ValueError("expected opaque RGB without tRNS")
        for y in range(0, im.height, 128):
            end = min(y + 128, im.height)
            patch = saved.crop((x, top+y, x + im.width, top+end))
            ref = im.crop((0, y, im.width, end))
            diff = abs(np.asarray(patch, np.int16) - np.asarray(ref))
            count += np.any(diff, axis=2).sum()
            maximum = max(maximum, diff.max())
    print(f"changed_pixels={count} max_delta={maximum}")
    if count:
        raise ValueError("original region changed")
