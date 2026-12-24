import json
import numpy as np
import sys
from PIL import Image, ImageFilter
from decision import assess, clipped_tiles, resized_trial, selective_scores
from photo_config import QUALITY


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
            # Film Grit intentionally compresses daylight as a dense print.
            # The metrics still appear for visual review of a manual choice.
            limits.update(daylight_drop=QUALITY["daylight_drop_percent"],
                          sky_hue=QUALITY["sky_hue_degrees"])
    keys=("skin","face_dim","face_shift","sky","sky_area","sky_gain",
          "foliage","foliage_area","foliage_gain")
    values.update({k:round(float(metrics[k]),4) for k in keys})
    print("colour_regions="+json.dumps(values),file=sys.stderr)
    risks=[k for k,limit in limits.items() if metrics[k]>=limit]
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
