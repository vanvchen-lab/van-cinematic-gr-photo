import json
import math
import numpy as np
import os
import subject_colour
import sys
from PIL import Image
from colour_balance import night_view, reflect_boxes
from decision import environmental_scores, shortlist, tune
from framing import compose, composition_grid, pad, safe_rect
from grading import grade
from matching import rank, PROFILES
from pathlib import Path
from quality import tone_review
from recipes import BRANDS, DISPLAY_LABELS, MONO, PHOTO_RECIPES, RECIPES
from safeguards import budget


def preview_font():
    from PIL import ImageFont

    ZH = {
        "positive": "正片",
        "negative": "负片",
        "bleach": "漂白",
        "golden": "黄金时刻",
        "bluehour": "蓝调时刻",
        "neon": "霓虹夜景",
        "portrait": "人像",
        "alpine": "高山晴日",
        "window": "窗框式",
        "mono": "单色",
        "standard": "标准", "vivid": "鲜艳", "softmono": "柔和单色",
        "hicontrast": "高反差黑白", "hdrtone": "高动态影调",
        "cinema_yellow": "电影黄", "cinema_green": "电影绿",
        "hardmono": "硬黑白",
        "cross": "正负逆冲",
        "retro": "复古",
        "print400": "彩负印相",
        "selective": "主体保色",
        "flash": "闪光直打",
    }
    ZH.update({k: v[1] for k,v in BRANDS.items()})
    font = None
    paths = (
        os.getenv("VAN_CJK_FONT", "").split(os.pathsep)
        if os.getenv("VAN_CJK_FONT")
        else [
            str(Path(sys.prefix) / "fonts" / "NotoSansSC.ttf"),
            str(Path(sys.prefix) / "fonts" / "NotoSansCJK-Regular.ttc"),
            "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/System/Library/Fonts/PingFang.ttc",
            "C:/Windows/Fonts/msyh.ttc",
        ]
    )
    for path in paths:
        try:
            candidate = ImageFont.truetype(path, 17)
            missing = bytes(candidate.getmask(chr(0xFFFF)))
            if all(
                bytes(candidate.getmask(ch)) != missing
                for ch in set("".join(ZH.values()))
            ):
                font = candidate
                break
        except (OSError, ValueError):
            continue
    if font is None:
        print(
            "WARNING font: " + " ".join(f"{k}={v}" for k, v in ZH.items()),
            file=sys.stderr,
        )
    return font, ZH


def source_weight(original, crop, family_scores):
    """When framing changes scene cues, retain a clear original family lead."""
    if original==crop:
        return .30
    first,other=family_scores
    # The profile prior has a 45-point family penalty. Normalise the actual
    # family margin against it; keep at least 20% of cropped evidence.
    return .68+.12*min(1.,max(0.,first-other)/45.)


def finalists(scores, locked=False):
    """Explicit masks bypass the global shortlist, so never rank its untested entries."""
    return list(scores)[:1 if locked else 3]


def recommend(content, context, selection, subject_mask=None, auto_strength=False, **options):
    if subject_mask is not None:
        return _recommend(content,context,selection,subject_mask,auto_strength,**options)
    view, flipped = night_view(content)
    if context is not None:
        context = night_view(context)[0]
    if flipped:
        for name in ("face_hints","skin_hints"):
            if options.get(name):
                options[name]=reflect_boxes(options[name],1.)
        for name in ("depth_map","focus_mask"):
            if options.get(name) is not None:
                options[name]=options[name].transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    result = _recommend(view,context,selection,None,auto_strength,**options)
    if flipped and selection.get("review_bodies"):
        selection["review_bodies"]=reflect_boxes(selection["review_bodies"],content.width)
    if flipped and "mask" in selection:
        selection["mask"]=selection["mask"].transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return result


def _recommend(content,context,selection,subject_mask,auto_strength,**options):
    local = {}
    # An automatic spatial effect must not silently cancel requested optics.
    optics_requested = any(options.get(k) is not None for k in ("depth_map","focus_mask"))
    scores = rank(content,subject_mask=subject_mask,selection=None if optics_requested else selection,
                  evidence=local,quiet=True,face_hints=options.pop("face_hints",()))
    if local.get("detector") in ("pixels", "yolox"):
        options["face_unavailable"] = True
    scene_faces=local.get("scene_faces",local["faces"])
    # A successful empty body detection is also usable evidence on a
    # native-size thumbnail. Do not suppress retries after detector failure.
    if (local.get("bodies") or (selection.get("preview") and max(content.size)<=640 and
            local.get("detector") in ("yolox","yolox+yunet") and "bodies" in local)):
        selection["review_bodies"]=local["bodies"]
    if "mask" in selection and subject_mask is None:
        reason = subject_colour.review_auto(content,selection["mask"],local["faces"],
                                             options.get("subject_style","natural"))
        print("selective_trial="+reason,file=sys.stderr)
        if reason != "ok":
            del selection["mask"], scores["selective"]
    automatic_mask = "selective" in scores and subject_mask is None
    if automatic_mask:
        del scores["selective"]
    scene = local["scene"]
    if context is not None and "selective" not in scores:
        original = {}
        prior = rank(context,evidence=original,quiet=True)
        # Source anchors the story. A visible face in a close crop takes priority.
        if not scene_faces or scene != "portrait":
            family=original["scene"]
            lead=max(v for k,v in prior.items() if PROFILES[k][0]==family)
            rival=max(v for k,v in prior.items() if PROFILES[k][0]!=family)
            weight=source_weight(family,scene,(lead,rival))
            combined = {k:weight*prior[k]+(1-weight)*v for k,v in scores.items()}
            scores = dict(sorted(combined.items(),key=lambda pair:-pair[1]))
            scene = original["scene"]
    region_matte=selection.get("mask") if automatic_mask else None
    scores=environmental_scores(content,scores,scene_faces,local["scene"],
                                  bodies=local.get("bodies",()),matte=region_matte)
    from preferences import apply, feedback, bonuses
    preferences = options.pop("preferences",None)
    rows=feedback(preferences) if preferences and subject_mask is None else []
    if rows:
        scores = apply(scores,scene,rows)
    scores = shortlist(content,scores,grade,options,local["faces"],
                       bodies=local.get("bodies",()),matte=region_matte,scene=local["scene"])
    if automatic_mask:
        from decision import resized_trial, selective_scores
        sample,boxes=resized_trial(content,local["faces"],{},320)
        matte=selection["mask"].resize(sample.size,Image.Resampling.BOX)
        style=options.get("subject_style","natural")
        if style=="auto":
            style=subject_colour.choose_style(sample, matte)
        view=subject_colour.render(sample,matte,style=style)
        d=selective_scores(sample,view,matte,boxes)
        fields=("skin","face_dim","face_shift","clip_risk","sky_area","sky_gain",
                "foliage_area","foliage_gain","colour_lost")
        print("selective_regions="+json.dumps({k:round(float(d[k]),4) for k in fields}),
              file=sys.stderr)
        a=np.asarray(matte)
        lum=np.asarray(view.convert("L"),float)
        gap=abs(lum[a>200].mean()-lum[a<40].mean()) if (a>200).any() and (a<40).any() else 255
        bg=np.asarray(sample)[a<40]
        richness=float(np.ptp(bg,axis=1).mean()) if len(bg) else 255
        score=max(0.,99.-2*d["loss"]-d["range_loss"]-d["clip_risk"]-.25*max(0,gap-70)
                  -.65*max(0,richness-10)-d["colour_lost"]-min(8.,d["skin"]))
        score=max(0.,min(100.,score+bonuses(scene,rows).get("selective",0.)))
        scores["selective"]=score
        scores=dict(sorted(scores.items(),key=lambda item:-item[1]))
        print(f"selective_fit={score:.2f} background_chroma={richness:.2f}",file=sys.stderr)
    key = next(iter(scores))
    if auto_strength and key!="selective":
        selection.update(tune(content,key,grade,options,local["faces"],bodies=local.get("bodies",()),matte=region_matte))
    picks=finalists(scores,locked=subject_mask is not None)
    gap=round(float(scores[picks[0]]-scores[picks[1]]),3) if len(picks)>1 else None
    print("decision_json="+json.dumps(dict(scene=scene,crop_scene=local["scene"],light=local["light"],
          detector=local["detector"],face_count=len(local["faces"]),scene_face_count=len(scene_faces),
          top3=picks,recipe=key,score_gap=gap,low_key_lights=bool(local.get("low_key_lights")),
          rich=bool(options.get("rich")),finish=bool(options.get("finish")),
          strength=selection.get("strength",options.get("strength",1.)),
          grain=selection.get("grain_scale",options.get("grain_scale",1.)))),file=sys.stderr)
    print(f"scene={scene} crop_scene={local['scene']} light={local['light']} detector={local['detector']} "
          "top3="+",".join(f"{k}:{scores[k]:.2f}" for k in picks))
    return scores


def preview_sheet(
    im,
    ratio,
    focal_y,
    focal_x,
    strength=1.0,
    grain=1.0,
    vignette=1.0,
    hdf=0.0,
    drc=0.0,
    clarity=0.0,
    fit="crop",
    width=0,
    grid="thirds", auto_strength=False, trial_width=None,
    preferences=None, rect=None, face_hints=(), skin_hints=(), legacy=False, original_gamut=False, rich=False, finish=False, focus_mask=None, depth_map=None, subject_mask=None, subject_original=False, subject_style="natural",
):
    from PIL import ImageDraw

    font, ZH = preview_font()
    evidence_width = width if trial_width is None else trial_width
    small, box = compose(im, ratio, fit, evidence_width, focal_y, focal_x, rect)
    thumb_w = 440
    thumb_h = round(thumb_w * box[1] / box[0])
    selection = {"preview":True}
    scores = recommend(small,im if fit=="crop" and im.size!=small.size else None,
                       selection,subject_mask,face_hints=face_hints, skin_hints=skin_hints,preferences=preferences,auto_strength=auto_strength,subject_style=subject_style,strength=strength,grain_scale=grain,vignette=vignette,
                       rich=rich,finish=finish,legacy=legacy,original_gamut=original_gamut,
                       hdf=hdf,drc=drc,clarity=clarity,depth_map=depth_map, focus_mask=focus_mask)
    subject_mask = selection.get("mask",subject_mask)
    trial_size = small.size
    selective_proof = None
    if evidence_width != width:
        proof_image,proof_box,proof_mask = small,box,subject_mask
        small, box = compose(im, ratio, fit, width, focal_y, focal_x, rect)
        def tile(mask):
            return mask.resize(small.size,Image.LANCZOS) if mask is not None else None
        subject_mask,depth_map,focus_mask = map(tile,(subject_mask,depth_map,focus_mask))
        # A valid tiny foreground or background can lose its pure endpoint
        # in the 440px quick tile. Do not invent colour by thresholding the
        # mask or discard the entire contact sheet. Render just selective at
        # the already validated proof size, then downsample the finished tile.
        if (proof_mask is not None and proof_mask.getextrema() == (0,255)
                and subject_mask.getextrema() != (0,255)):
            selective_proof = (proof_image,proof_box,proof_mask,selection.get("review_bodies",()))
            print(f"selective_tile_source=proof_size {proof_image.size}",file=sys.stderr)
        del proof_image,proof_box,proof_mask
        sx,sy = small.width/trial_size[0],small.height/trial_size[1]
        for key in ("review_bodies",):
            if key in selection:
                selection[key]=[tuple(round(v*(sx if i%2==0 else sy)) for i,v in enumerate(body))
                                for body in selection[key]]
    print(f"preview_trial_size={trial_size} tile_size={small.size} tone_review_target={next(iter(scores))}",
          file=sys.stderr)
    strength = selection.get("strength",strength)
    grain = selection.get("grain_scale",grain)
    picks=finalists(scores,locked=subject_mask is not None and "mask" not in selection)
    names = list(PHOTO_RECIPES if subject_mask is not None else RECIPES)
    cols = 6 if ratio < 1 else 2
    # Keep every recipe visible. The source comparison is an additional slot
    # and must not overwrite the final recipe when selective is present.
    slots = len(names) + (1 if subject_mask is not None else 0)
    rows = (slots + cols - 1) // cols
    sheet = Image.new("RGB", budget((cols * thumb_w, rows * (thumb_h + 26))), (18, 18, 18))
    d = ImageDraw.Draw(sheet)
    masks = {}
    for i, name in enumerate(names):
        report={} if name==next(iter(scores)) else None
        render_image,render_box,render_mask,bodies = (small,box,subject_mask,selection.get("review_bodies",()))
        if name=="selective" and selective_proof is not None:
            render_image,render_box,render_mask,bodies = selective_proof
        hints=skin_hints
        if name=="film_grit" and not (hints or legacy or original_gamut):
            from protection import print_body_hints
            hints,available=print_body_hints(small,selection)
            if report is not None:
                report["body_detector_available"]=available
        g = grade(
            render_image,
            name, report=report,
            face_hints=face_hints, skin_hints=hints, finish=finish, depth_map=depth_map, focus_mask=focus_mask, subject_mask=render_mask, subject_original=subject_original, subject_style=subject_style, masks=masks, legacy=legacy, original_gamut=original_gamut, rich=rich,
            strength=strength,
            grain_scale=grain,
            vignette=vignette,
            hdf=hdf,
            drc=drc,
            clarity=clarity,
        )
        if report is not None:
            sheet.info['tone_review']=tone_review(render_image, g, name, report=report,
                                                  bodies=bodies)
        y8 = np.asarray(g.convert("L"))
        tone_score = (
            100
            - 70 * ((y8 < 5) | (y8 > 250)).mean()
            - abs(y8.mean() - 90) * 0.25
            - abs(y8.std() - 52) * 0.2
        )
        g = pad(g, render_box, 14 if ratio == 2 else 0).resize((thumb_w, thumb_h), Image.LANCZOS)
        # Contrast-weighted centroid distance to thirds intersections.
        active_w, active_h = (
            max(1, round(n * scale))
            for n, scale in zip(y8.shape[::-1], (thumb_w / render_box[0], thumb_h / render_box[1]))
        )
        intensity = np.asarray(
            Image.fromarray(y8).resize((active_w, active_h)), dtype=float
        )
        weights = abs(intensity - intensity.mean()) + 0.01
        cy, cx = [
            (np.average(axis, weights=weights) + 0.5 - n / 2) / extent + 0.5
            for axis, n, extent in zip(
                np.indices(weights.shape), weights.shape, (thumb_h, thumb_w)
            )
        ]
        comp = 100 * (
            1
            - min(
                1,
                2
                * math.hypot(
                    min(abs(cx - t) for t in (1 / 3, 2 / 3)),
                    min(abs(cy - t) for t in (1 / 3, 2 / 3)),
                ),
            )
        )
        score = scores[name]
        if grid != "none":
            g = Image.blend(g, composition_grid(g, grid), 0.45)
        if ratio < 1 and grid != "none":
            ImageDraw.Draw(g).rectangle(safe_rect(g.size), outline="#ffd36b", width=2)
        x = (i % cols) * thumb_w
        y = (i // cols) * (thumb_h + 26)
        sheet.paste(g, (x, y + 26))
        label = (DISPLAY_LABELS.get(name, name) + " " + (ZH[name] if font else "")
                 + f" fit {score:.1f} tone {tone_score:.0f} comp {comp:.0f}")
        if rich and name not in MONO and name not in ("standard","selective"):
            label = "R+ " + label
        if finish and name not in ("standard", "hicontrast","selective"):
            label = "F+ " + label
        face = font
        while face and face.size > 9 and d.textlength(label, font=face) > 338:
            face = face.font_variant(size=face.size-1)
        d.text((x+8, y+1), label, fill=(240, 240, 240), font=face)
    if subject_mask is not None:
        # Fill the last comparison slot with the ungraded source.
        slot = len(names)
        x = (slot % cols) * thumb_w
        y = (slot // cols) * (thumb_h+26)
        reference = pad(small,box,14 if ratio==2 else 0)
        sheet.paste(reference.resize((thumb_w,thumb_h),Image.LANCZOS),(x,y+26))
        d.text((x+8,y+1),"Original",font=font,fill="white")
    i = names.index(next(iter(scores)))
    score = scores[names[i]]
    for rank_no, candidate in enumerate(picks,1):
        slot=names.index(candidate)
        d.text(((slot % cols)*thumb_w+352,(slot // cols)*(thumb_h+26)+1),
               f"TOP {rank_no}", font=font, fill="gold" if rank_no==1 else "#a9d7ef")
    sheet.info["finalists"]=picks
    print(f"recommended={names[i]} score={score:.2f} grid={grid}")
    sheet.info["recipes"] = len(names)
    sheet.info["mask_review"]=bool(subject_mask is not None and subject_mask.info.get("review"))
    return sheet
