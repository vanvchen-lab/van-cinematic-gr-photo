"""Compare rendered candidates in the final frame, preserving source evidence."""
import json
import sys
import numpy as np
from PIL import Image
from photo_config import QUALITY


def _project(boxes, source_size, dest_size, origin=(0,0)):
    sx,sy=(out/src for src,out in zip(source_size,dest_size))
    ox,oy=origin
    return [((l-ox)*sx,(t-oy)*sy,(r-ox)*sx,(b-oy)*sy) for l,t,r,b in boxes]


def _background(size, faces, bodies, matte=None):
    w,h=size
    free=np.ones((h,w),bool)
    # Reuse a person matte that passed automatic face and edge checks. Broad body boxes
    # often include large parts of the sky between the head and shoulders.
    covered=None
    if matte is not None:
        # Accessory or edge review keeps a larger buffer. This only informs
        # colour comparison and never modifies the matte or the crop.
        review=bool(matte.info.get("review"))
        from PIL import ImageFilter
        sample=matte if matte.size==size else matte.resize(size,Image.Resampling.BOX)
        covered=np.asarray(sample)>160
        free=np.asarray(sample.filter(ImageFilter.MaxFilter(7 if review else 3)))<(4 if review else 24)
    for boxes,body in ((faces,False),(bodies,True)):
        for l,t,r,b in boxes:
            x0,y0=max(0,int(l)),max(0,int(t))
            x1,y1=min(w,int(np.ceil(r))),min(h,int(np.ceil(b)))
            if x1>x0 and y1>y0:
                # Keep the entire box for any additional person absent
                # from the matte and always exclude every detected face.
                if body and covered is not None and covered[y0:y1,x0:x1].mean()>=.10:
                    continue
                free[y0:y1,x0:x1]=False
    return free


def landscape_zones(a, faces=(), bodies=(), matte=None):
    """Fixed source-pixel tests for sky/cool distance and foliage candidates.

    Never infer a larger sky just because one trial has turned shadows blue.
    Boxes protect blue and green clothing from participating in these tests.
    """
    h,w=a.shape[:2]
    free=_background((w,h),faces,bodies,matte)
    red,green,blue=np.asarray(a,np.float32).transpose(2,0,1)
    # Include subdued blue under cloud and a low horizon. Give preference to
    # the upper field to avoid counting blue pavement below the subject.
    sky=free&(blue>red+12)&(blue>green+3)&(blue>55)
    sky[(3*h+3)//4:]=False
    leaf=free&(green>red-4)&(green>blue+11)&(green>38)
    # Overcast skies can be nearly neutral. Require a broad, brighter upper
    # field *above* cooler hills or olive foliage in the same columns. A pale
    # wall or a yellow surface alone is poor evidence of an outdoor scene.
    if h>=8 and w>=8:
        pale=free&(green>145)&(abs(red-green)<18)&(abs(blue-green)<22)
        pale[(h+1)//2:]=False
        olive=free&(green>45)&(green-blue>18)&(red-green<=.30*(green-blue))
        hills=free&(green-red>8)&(abs(blue-green)<10)&(green>50)
        # Read the order of sky and ground in each column. Do not assume
        # that the horizon is near the centre or fully visible past a torso.
        higher=np.maximum.accumulate(np.where(pale,green,0.),axis=0)
        under=np.cumsum(pale,axis=0)>=.08*h
        ground=(leaf|olive|hills)&under&(higher>green+32)
        overlap=ground.sum(0)>=.08*h
        if overlap.mean()>=.22:
            sky |= pale
            sky[:3*h//4] |= hills[:3*h//4]
            leaf |= olive&under
            sky &= ~leaf
    return sky,leaf


def _zone_scores(a,b,spread,chroma,zones,rich):
    scores={}
    for name,area in zip(("sky","foliage"),zones):
        scores[name+"_area"]=float(area.mean())
        scores[name]=scores[name+"_gain"]=0.
        if area.sum()<max(12,.003*area.size) or chroma.mean()<=3:
            continue
        before,after=spread[area],chroma[area]
        rgb0,rgb1=a[area],b[area]
        gain=after-before
        scores[name+"_gain"]=float(gain.mean())
        # Ignore variation along the original colour axis. Removing the
        # achromatic part also makes the measure independent of exposure.
        axis=rgb0-rgb0.mean(1,keepdims=True)
        new=rgb1-rgb1.mean(1,keepdims=True)
        projection=(new*axis).sum(1)/np.maximum(1.,(axis*axis).sum(1))
        drift=np.ptp(new-np.maximum(0.,projection)[:,None]*axis,axis=1)
        # Do not reward already vivid originals for moving further. Allow
        # restrained hue separation and a larger gain in R+ midtones.
        allowance=(37. if rich else 27.)-np.clip((before-82)*.24,0.,16.)
        # Tiny chroma in pale clouds is not a reliable hue direction.
        # Check added colour there, allowing a mild warm/cool paper tint.
        drift=np.where(before<10.,np.maximum(0.,after-6.),drift)
        turn=np.maximum(0.,drift-(11.+.11*before))
        over=np.maximum(0.,gain-allowance)
        error=over+.8*turn
        cost=.12*float(error.mean())+.06*float(np.percentile(error,85))
        scores[name]=min(5.,cost)*min(1.,scores[name+"_area"]/.055)
    return scores


def _trial_keys(scores, count, zones, scene, people, *, setting=False):
    """Reserve a real landscape trial without changing the scene classifier."""
    chosen=list(scores)[:count]
    if not people or scene=="gray":
        return chosen
    from matching import PROFILES
    def kind(key):
        return PROFILES.get(key,(None,))[0]
    sky,leaf=zones
    outdoor=sky|leaf
    supported=outdoor.mean()>=.075 and (outdoor.mean(0)>.10).mean()>=.22
    if not supported and not setting:
        return chosen
    # Keep both directions even after a preference or source prior reorder.
    for family in ("portrait","land"):
        if any(kind(k)==family for k in chosen):
            continue
        candidate=next((k for k in scores if kind(k)==family),None)
        if candidate is None:
            continue
        if len(chosen)>=10:
            i=next(i for i in reversed(range(len(chosen))) if kind(chosen[i]) not in
                   ("portrait","land") or sum(kind(k)==kind(chosen[i]) for k in chosen)>1)
            chosen.pop(i)
        chosen.append(candidate)
    return chosen


def _clip_risk(u, v, lost, channels):
    """Anticipate final delivery warnings in a small trial, before selecting it."""
    if min(u.shape)<24:
        return 0.
    h,w=u.shape
    tw,th=(max(1,(n+11)//12) for n in (w,h))
    x,y=np.arange(0,w,tw),np.arange(0,h,th)
    area=np.minimum(th,h-y)[:,None]*np.minimum(tw,w-x)
    def worst(field):
        count=np.add.reduceat(np.add.reduceat(field,y,axis=0),x,axis=1)
        return float((count/area).max())
    shadows=QUALITY["shadow_stop"]
    highlights=QUALITY["highlight_start"]
    increase=max((v<shadows).mean()-(u<shadows).mean(),
                 (v>=highlights).mean()-(u>=highlights).mean())
    # Compare newly lost detail, never absolute darkness or brightness.
    ratio=max(100*increase/QUALITY["tone_growth_percent"],
              worst(lost)/QUALITY["local_tone"],
              worst(channels.any(axis=2))/QUALITY["local_channel"])
    return float(min(8.,6*max(0.,ratio-.8)))


def assess(src, out, faces=(), *, rich=False, bodies=(), zones=None, matte=None):
    a, b = (np.asarray(x, dtype=np.float32) for x in (src, out))
    u, v = (np.asarray(x.convert("L"), dtype=np.float32) for x in (src,out))
    # Only penalize information lost in this rendering. Keep true silhouettes.
    lost = ((u>12)&(v<5)) | ((u<243)&(v>250))
    channels = ((a>7)&(b<=1)) | ((a<248)&(b>=254))
    clip_risk=_clip_risk(u,v,lost,channels)
    tiles = [p.mean() for row in np.array_split(lost,min(6,len(lost)))
             for p in np.array_split(row,min(6,row.shape[1]),axis=1)]
    loss = 45*lost.mean()+14*max(tiles)+20*channels.mean()
    # A small coloured light or flower can lose its hue even when
    # whole-frame clipping is negligible. Ignore isolated noisy pixels.
    accents = np.ptp(a,axis=2)>100
    if accents.sum()>=max(16,.005*u.size) and np.ptp(b,axis=2).mean()>3:
        loss += min(3.,8*channels.any(axis=2)[accents].mean())
    # Use both tonal tails, not an absolute target mean that penalizes night.
    lo,mid,hi = np.percentile(u,[5,50,95])
    low,center,high = np.percentile(v,[5,50,95])
    width = hi-lo
    range_loss = 0.
    if width>24:
        # A flat image can benefit from a modest stretch. For a broad input,
        # favour a smooth shoulder and penalize crushed local separation.
        target = np.clip((175-width)*.22,-4,18)
        range_loss = max(0,abs((high-low)-width-target)-6)*.14
        range_loss += .18*max(0,abs(center-mid)-(10 if mid<65 else 19))
    spread = np.ptp(a,axis=2)
    chroma = np.ptp(b,axis=2)
    if zones is None:
        zones=landscape_zones(a,faces,bodies,matte)
    regional=_zone_scores(a,b,spread,chroma,zones,rich)
    # Keep broad vegetation from becoming an electric green field.  This is
    # measured against the same source foliage zone used above, so a green
    # jacket or a small sign cannot trigger the guard.  Alpine is exempted at
    # the cost stage because it is the deliberate high-green exception.
    green_guard = 0.0
    if len(zones) > 1:
        foliage = zones[1]
        if foliage.sum() >= max(12, .003 * foliage.size):
            r0, g0, b0 = a.transpose(2, 0, 1)
            r1, g1, b1 = b.transpose(2, 0, 1)
            src_excess = g0 - np.maximum(r0, b0)
            out_excess = g1 - np.maximum(r1, b1)
            source_green = foliage & (src_excess > 2.)
            if source_green.sum() >= max(12, .002 * foliage.size):
                added = np.maximum(0., out_excess[source_green] - src_excess[source_green]
                                   - QUALITY["green_guard_start"])
                green_guard = min(
                    QUALITY["green_guard_max"],
                    QUALITY["green_guard_weight"] * float(added.mean())
                    + QUALITY["green_guard_percentile_weight"]
                    * float(np.percentile(added, 90)),
                )
    # Suppress a further push on already intense colour. Grey originals and
    # intentional monochrome need no saturation target.
    palette = 0.
    if chroma.mean()>3 and spread.mean()>6:
        muted = np.clip((55-spread.mean())/40,0,1)
        change = chroma.mean()-spread.mean()
        palette += max(0,abs(change-4*muted)-(15 if rich else 7))*.18
        palette += 18*np.maximum(0,(chroma>210).mean()-(spread>210).mean())
        # A blue ridge or a patch of foliage may clip perceptually without
        # hitting an RGB endpoint. Count added colour on broad surfaces only.
        red,green,blue=a.transpose(2,0,1)
        natural=((blue>red+12)&(blue>green+3))|((green>red-3)&(green>blue+12))
        allowance=(41 if rich else 30)-8*natural-10*(u<87)-12*(spread>125)
        overflow=np.maximum(0,chroma-spread-np.maximum(14,allowance))
        # A new purple cast can hide behind an unchanged channel range.
        sky=(blue>green+7)&(green>red+8)&(spread>25)&(u>42)
        dst_r,dst_g,dst_b=b.transpose(2,0,1)
        fraction=(green-red)/np.maximum(1.,blue-red)
        angle=(dst_g-dst_r)/np.maximum(1.,dst_b-dst_r)
        turn=np.where(sky,np.clip(fraction-angle-.10,0,.5)*np.minimum(110,spread),0)
        excess=overflow+turn
        palette+=min(6.,.24*max(0.,float(excess.mean())-.25)
                     +.075*max(0.,float(np.percentile(excess,90))-1))
    # A coherent accent on an otherwise quiet background carries the
    # subject even if its contribution to mean saturation is negligible.
    if .004 <= accents.mean() <= .25 and spread.size>=64:
        interior = accents[1:-1,1:-1] & accents[1:-1,:-2] & accents[1:-1,2:]
        interior &= accents[:-2,1:-1] & accents[2:,1:-1]
        if interior.sum() >= 12:
            src_colour = a[1:-1,1:-1][interior]
            dst_colour = b[1:-1,1:-1][interior]
            src_colour -= src_colour.mean(1,keepdims=True)
            dst_colour -= dst_colour.mean(1,keepdims=True)
            kept = (src_colour*dst_colour).sum(1)/(src_colour**2).sum(1)
            palette += min(3.,6*float(np.maximum(0,.72-kept).mean()))
    # Measure source warm/cool separation on the same pixels in both renders.
    # Neither impose a colour cast on neutral photos nor penalise monochrome.
    harmony=0.
    if chroma.mean()>3 and spread.mean()>6:
        temperature=a[:,:,0]-a[:,:,2]
        rendered=b[:,:,0]-b[:,:,2]
        useful=(u>24)&(u<235)
        warm=(temperature>18)&useful
        cool=(temperature<-18)&useful
        if min(warm.mean(),cool.mean())>=.055:
            before=temperature[warm].mean()-temperature[cool].mean()
            after=rendered[warm].mean()-rendered[cool].mean()
            harmony=min(4.,max(0.,.80-after/before)*6+max(0.,after/before-1.35)*3)
    # Compare light across the same source zones; isolated lamps, deep
    # silhouettes and specular highlights must not set the target.
    separation=0.
    if width>45 and 38<mid<212:
        shadows=(u>=lo)&(u<mid-12)&(u>12)
        lights=(u<=hi)&(u>mid+12)&(u<243)
        if min(shadows.mean(),lights.mean())>.08:
            original=u[lights].mean()-u[shadows].mean()
            measured=v[lights].mean()-v[shadows].mean()
            # A hazy midtone range benefits from gentle separation, whereas
            # high contrast scenes benefit from a softer shoulder.
            goal=np.clip(1.07-(width-100)*.0012,.94,1.12)
            separation=min(4.,max(0.,abs(measured/original-goal)-.035)*13.)
    # Whites and lightly coloured midtones reveal unwanted colour casts.
    # Ignore clipping, dark noise and areas that were already strongly tinted.
    whites=(spread<12)&(u>125)&(u<242)
    cast=0.
    if whites.mean()>.04:
        added=np.maximum(0,chroma[whites]-spread[whites]-8)
        cast=min(4.,float(added.mean())*.16)
    skin = 0.
    face_shift=face_shade=0.
    modelling=0.
    for x,y,r,t in faces:
        region = np.s_[y:t,x:r]
        if not u[region].size:
            continue
        if u[region].size>=64:
            # Preserve side light and facial relief; discount isolated highlights.
            lo0,hi0=np.percentile(u[region],[15,85])
            lo1,hi1=np.percentile(v[region],[15,85])
            if hi0-lo0>18:
                ratio=(hi1-lo1)/(hi0-lo0)
                modelling=max(modelling,min(4.,5*max(0.,.78-ratio,ratio-1.38)))
        change = (b[region]-v[region][...,None])-(a[region]-u[region][...,None])
        drift = np.mean(np.abs(change))
        # Check the upper tail inside the face, not hair/background corners.
        # A lipstick shift can vanish in the mean of a group or of one face.
        local=0.
        if chroma.mean()>3 and change.shape[0]*change.shape[1]>=36:
            h,w=change.shape[:2]
            core=change[h//10:h-h//10,w//8:w-w//8]
            swing=np.ptp(core,axis=2)
            peak=np.percentile(swing,98)
            local=min(7.,.14*max(0.,peak-15))
        shade=0.
        if change.shape[0]*change.shape[1]>=36:
            h,w=change.shape[:2]
            core=np.s_[h//5:h-h//5,w//5:w-w//5]
            orig=u[region][core]
            diff=v[region][core]-orig
            drop=-float(np.median(diff))
            # Protect existing shade. Never drive a face to an absolute
            # target or reward brightening merely for its own sake.
            shadow=np.clip((155.-float(orig.mean()))/54.,0.,1.)
            shade=min(16.,2.1*shadow*max(0.,drop-3.))
            face_shade=max(face_shade,drop)
            face_shift=max(face_shift,float(np.percentile(np.ptp(change[core],axis=2),95)))
        dim = np.maximum(0, u[region]-v[region]-22).mean()
        skin = max(skin, shade+local+.38*max(0,drift-3)+.25*dim+45*lost[region].mean()+.16*max(0,(u[region]-v[region]).mean()-6))
    # Distinguish scene-preserving local contrast from crushed texture.
    def detail(z):
        return sum(np.abs(np.diff(z,axis=k)).mean() for k in (0,1) if z.shape[k]>1)
    loss += 5*max(0,.8-detail(v)/max(1.,detail(u))) if detail(u)>2 else 0
    # Exclude common-mode exposure and grain from the colour score.
    # A low-chroma source should never be forced into artificial colour.
    delta=b-a
    motion=np.abs(delta-delta.mean(axis=2,keepdims=True)).mean(axis=2)
    useful=(spread>14)&(u>22)&(u<236)
    visible=min(1.,float(np.abs(delta).mean())/15)
    character=0.
    if useful.mean()>.08 and chroma.mean()>3:
        character=float(np.minimum(24,motion[useful]).mean())
        visible=.38*visible+.62*min(1.,character/(12 if rich else 8))

    # A highly saturated source needs restraint. Measure the fraction of
    # already vivid midtone pixels and charge only when the render keeps
    # pushing those pixels while the overall change is already conspicuous.
    # This keeps alpine's green exception available without making vivid,
    # Sony and Velvia looks the automatic answer for every colourful view.
    source_vivid = float(((spread > 120) & (u > 24) & (u < 236)).mean())
    vivid_push = max(0., character - QUALITY["source_vivid_visibility_floor"])
    source_guard = min(
        6.,
        max(0., source_vivid - QUALITY["source_vivid_threshold"])
        * QUALITY["source_vivid_weight"] * vivid_push / 12.,
    )

    return dict(colour_change=character,clip_risk=clip_risk,cast=cast,separation=float(separation),harmony=float(harmony),modelling=float(modelling),range_loss=float(range_loss),palette=float(palette),loss=float(loss),channels=float(channels.mean()),skin=float(skin),face_shift=face_shift,face_dim=face_shade,visible=visible,source_vivid=source_vivid,source_guard=source_guard,green_guard=float(green_guard),**regional)


def selective_scores(src, rendered, matte, faces):
    """Count the background colour lost to an automatic monochrome matte.

    A low global average can hide a blue ridge or a strip of green behind a
    portrait. Ignore the person's clothes and the feathered mask boundary.
    """
    rgb=np.asarray(src,np.float32)
    outside=np.asarray(matte)<40
    zones=tuple(area & outside for area in landscape_zones(rgb,faces,matte=matte))
    metrics=assess(src,rendered,faces,zones=zones)
    reduction=np.ptp(rgb,axis=2)-np.ptp(np.asarray(rendered,np.float32),axis=2)
    # Only charge for colour above a quiet background. Bound the influence
    # of isolated highlights and saturated light sources.
    lost=np.clip(reduction-20.,0.,55.)
    cost=0.
    for name,area in zip(("sky","foliage"),zones):
        if area.sum()>=max(12,.003*area.size):
            metrics[name+"_gain"]=-float(reduction[area].mean())
            cost+=float(lost[area].sum())/area.size
    metrics["colour_lost"]=min(10.,.65*cost)
    return metrics


def render_cost(metrics):
    """Use the same colour and light priorities for recipe and strength."""
    # Take the greater of global and regional colour costs. This prevents
    # double penalising the same sky while retaining a small foliage penalty.
    regional=metrics["sky"]+metrics["foliage"]
    # Face hue and face luminance are separate failure modes. They must be
    # part of recipe selection, otherwise an attractive landscape score can
    # beat a visibly safer portrait rendering in a people-plus-scenery frame.
    face_guard = (
        QUALITY["face_guard_shift"] * max(0., metrics.get("face_shift", 0.) - 3.)
        + QUALITY["face_guard_dim"] * max(0., metrics.get("face_dim", 0.) - 1.)
    )
    green_guard = 0. if metrics.get("_recipe") == "alpine" else metrics.get("green_guard", 0.)
    return (2*metrics["loss"]+max(metrics["palette"],regional)+sum(metrics[k] for k in (
        "skin","range_loss","harmony","modelling","separation","cast","clip_risk"))
        + face_guard + metrics.get("source_guard", 0.) + green_guard)


def environmental_scores(content, scores, faces, scene, *, bodies=(), matte=None):
    """Let daylight scenery compete in an environmental portrait.

    Use visible area and horizontal support outside detected people. The original
    scene label, user preferences and explicit mask policy are unaffected.
    """
    if scene not in ("portrait","land") or "selective" in scores:
        return scores
    if not len(faces) and (not len(bodies) or scene=="land"):
        return scores
    from matching import PROFILES
    w,h=128,96
    projected=_project(faces,content.size,(w,h))
    coverage=1-_background((w,h),projected,()).mean()
    valid=_background((w,h),projected,_project(bodies,content.size,(w,h)),matte)
    if coverage>.28 or valid.mean()<.085 or valid.all():
        return scores
    sample=np.asarray(content.resize((w,h)),np.float32)
    sky,leaves=landscape_zones(sample,projected,_project(bodies,content.size,(w,h)),matte)
    if coverage>.085 or valid.mean()<.42:
        # The subject occupies most of the frame. Let the best matching
        # outdoor style overcome the family prior only if it renders better.
        if scene!="portrait":
            return scores
        fields=sky|leaves
        strength=min(1.,fields.mean()/.35)
        if fields.mean()<.085 or (fields.mean(0)>.10).mean()<.22:
            return scores
        key=next((k for k in scores if PROFILES[k][0]=="land"),None)
        if key is None:
            return scores
        revised=dict(scores)
        revised[key]=float(max(scores[key],max(scores.values())-12+5*strength))
        return dict(sorted(revised.items(),key=lambda item:-item[1]))
    rgb=sample/255
    r,g,b=rgb.transpose(2,0,1)
    y=.213*r+.715*g+.072*b
    mean=round(float(y[valid].mean()),5)
    colour=round(float(np.ptp(rgb,axis=2)[valid].mean()),5)
    contrast=round(float(y[valid].std()),5)
    if mean<.24 or contrast<.045:
        return scores
    sky=sky&(y>.27)
    if mean<.30 and (sky&(y>.35)).mean()<.18:
        return scores
    foliage=leaves&(y>.14)
    rows=sky[:h//2].mean(0)
    leaves=foliage[h//3:].mean(0)
    sky_support=min((rows>.25).mean(),rows.mean()*1.75)
    leaf_support=min((leaves>.20).mean(),leaves.mean()*2)
    field=(sky|foliage).mean()
    support=min(max(sky_support,leaf_support),field*2)
    if support<.33:
        return scores
    # A single intense wall or garment must not turn a close portrait into a landscape.
    landscape=np.clip((support-.33)/.48,0,1)*np.clip((.085-coverage)/.065,0,1)
    if scene=="land":
        family="portrait"
        light="side" if contrast>.22 else "soft"
        weight=np.clip(coverage/.006,0,1)
    else:
        family="land"
        light="hard" if contrast>.205 else "cool" if sky_support>.5 else "soft"
        weight=landscape
    if weight<=0:
        return scores
    fit={}
    for key in scores:
        kind,typ,m,c,s=PROFILES[key]
        if kind==family:
            fit[key]=32*abs(mean-m)+55*abs(contrast-c)+42*abs(colour-s)+3*(light!=typ)
    revised=dict(scores)
    for key in sorted(fit,key=fit.get)[:2]:
        candidate=max(scores.values())-9+10*weight-(fit[key]-min(fit.values()))
        revised[key]=float(max(revised[key],min(100,candidate)))
    return dict(sorted(revised.items(),key=lambda item:-item[1]))


def shortlist(content, scores, render, options, faces=(), *, bodies=(), scene=None, matte=None):
    if next(iter(scores))=='selective':
        return scores
    native_options = dict(options,vignette=0)
    options = dict(options)
    probe,boxes = resized_trial(content,faces,options,256)
    trials = {}
    adjusted = dict(scores)
    # Admit close alternatives without letting untested options win.
    count = min(10,max(6,sum(v>=max(scores.values())-9 for v in scores.values())))
    projected=_project(bodies,content.size,probe.size)
    zones=landscape_zones(np.asarray(probe,np.float32),boxes,projected,matte)
    people_present=bool(len(faces) or len(bodies))
    setting=False
    if people_present and scene in ("land","sunset","dusk","night"):
        # Amber hills, a night skyline or a colourless snowy landscape may
        # contain little blue or green. Offer a comparison, never a free bonus.
        free=_background(probe.size,boxes,projected,matte)
        if free.mean()>=.20 and (free.mean(0)>.1).mean()>=.30:
            light=np.asarray(probe.convert("L"))[free]
            setting=np.ptp(np.percentile(light,[2,98]))>=36
    keys=_trial_keys(scores,count,zones,scene,people_present,setting=setting)
    for key in keys:
        photo = render(probe,key,**options)
        d = assess(probe,photo,boxes,rich=options.get("rich",False),zones=zones)
        d["_recipe"] = key
        risk = render_cost(d)
        d.pop("_recipe", None)
        adjusted[key] = float(np.clip(scores[key]-risk-10*(1-d['visible']),0,100))
        trials[key] = {k:round(float(v),4) for k,v in d.items()}
    # At native scale assess colour before optical blur. Trial-size renders above
    # include the actual blur; cropped tiles have no valid convolution context.
    for effect in ("depth_map","focus_mask"):
        native_options.pop(effect,None)
    if max(content.size)>640:
        samples=native_regions(content,faces,with_geometry=True)
        # Native penalties only lower scores. Stop once all current finalists
        # have been reviewed, including any replacement from below rank three.
        reviewed=set()
        while True:
            leaders=sorted(trials,key=lambda k:-adjusted[k])[:3]
            key=next((k for k in leaders if k not in reviewed),None)
            if key is None:
                break
            reviewed.add(key)
            risks=[]
            for tile,regions,geometry,(x,y) in samples:
                opts=dict(native_options,faces=geometry)
                if opts.get("skin_hints"):
                    opts["skin_hints"]=[tuple((c*content.size[i%2]-(x,y)[i%2])/tile.size[i%2]
                                              for i,c in enumerate(box)) for box in opts["skin_hints"]]
                out=render(tile,key,**opts)
                people=_project(bodies,tile.size,tile.size,(x,y))
                local=None if matte is None else matte.crop((x,y,x+tile.width,y+tile.height))
                d=assess(tile,out,regions,rich=options.get("rich",False),bodies=people,matte=local)
                palette=max(d["palette"],d["sky"]+d["foliage"])
                risks.append(.30*d["loss"]+.15*d["skin"]+.08*palette+.12*d["modelling"]
                             + (.10*d.get("green_guard", 0.) if key != "alpine" else 0.))
            penalty=min(3.,.6*max(risks)+.4*sum(risks)/len(risks))
            adjusted[key]=max(0.,adjusted[key]-penalty)
            trials[key].update(native_penalty=round(penalty,4),native_regions=len(samples))
    # An unrendered candidate must never win by avoiding evaluation.
    best = sorted(trials,key=lambda k:-adjusted[k])
    print('trials='+json.dumps(trials),file=sys.stderr)
    print('chosen='+best[0],file=sys.stderr)
    # Keep preview fit values monotone even if the rendered set incurred loss.
    remaining=[key for key in scores if key not in trials]
    for key in remaining:
        adjusted[key] = min(adjusted[best[-1]],adjusted[key])
    return {k:adjusted[k] for k in best+remaining}


def source_quality(content):
    if max(content.size)<=640:
        return _sample_quality(content)
    w,h=content.size
    samples=[_sample_quality(content)]
    for x in (0,max(0,w-320)//8*8):
        for y in (0,max(0,h-320)//8*8):
            samples.append(_sample_quality(content.crop((x,y,min(x+320,w),min(y+320,h)))))
    return {k:round(float(np.percentile([s[k] for s in samples],75)),3) for k in samples[0]}


def _sample_quality(content):
    """Native central sample. These are risk indicators, not edit provenance."""
    x,y = (max(0,(n-640)//16*8) for n in content.size)
    sample = content.crop((x,y,min(x+640,content.width),min(y+640,content.height)))
    u = np.asarray(sample.convert("L"),np.float32)
    noise = block = 0.
    if min(u.shape)>=16:
        cross = u[1:,1:]+u[:-1,:-1]-u[1:,:-1]-u[:-1,1:]
        noise = float(np.median(abs(cross)) / 1.349)
        for z in (u,u.T):
            changes = np.abs(np.diff(z,axis=1))
            phase = [np.mean(changes[:,k::8]) for k in range(8)]
            block = max(block,float(max(phase)-np.median(phase)))
    spread = np.ptp(np.asarray(sample),axis=2)
    return dict(noise=round(noise,3),block=round(block,3),
                vivid=round(float((spread>170).mean()),4),
                highlights=round(float((u>249).mean()),4),
                extremes=round(float(((u<6)|(u>249)).mean()),4))


def tune(content,key,render,options,faces,*,bodies=(),matte=None):
    quality = source_quality(content)
    noisy = min(1., max(0., (quality["noise"]-2)/7, (quality["block"]-2)/10))
    # Existing silhouettes are not new clipping. Rich mode checks shadow
    # detail in each rendered trial, and reserves headroom for actual lights.
    extremes = quality["highlights" if options.get("rich") else "extremes"]
    dense = min(1.,quality["vivid"]*4+extremes*2)
    opts = dict(options)
    grain = float(opts.get("grain_scale",1.))
    if noisy:
        grain = round(grain*(1-.75*noisy),6)
    opts["grain_scale"] = grain
    probe,boxes = resized_trial(content,faces,opts,384)
    zones=landscape_zones(np.asarray(probe,np.float32),boxes,_project(bodies,content.size,probe.size),matte)
    costs = {}
    regions = {}
    for level in (.70,.85,1.,1.10,1.20):
        opts["strength"] = level
        d = assess(probe,render(probe,key,**opts),boxes,rich=opts.get("rich",False),zones=zones)
        regions[level]={field:round(float(d[field]),4) for field in
                        ("skin","face_shift","face_dim","sky","sky_gain","sky_area","foliage","foliage_gain","foliage_area","clip_risk")}
        d["_recipe"] = key
        risk = render_cost(d)
        d.pop("_recipe", None)
        target = 1.10-.23*dense-.12*noisy
        costs[level] = round(risk+24*(level-target)**2+7*(1-d["visible"]),4)
    level = min(costs,key=costs.get)
    print("strength_regions="+json.dumps(regions),file=sys.stderr)
    print(f"auto_strength={level} grain_scale={grain} quality={json.dumps(quality)} costs={json.dumps(costs)}",
          file=sys.stderr)
    return dict(strength=level,grain_scale=grain)


def clipped_tiles(source,graded):
    """Max new luminance and individual channel clipping on a local grid."""
    tw,th = (max(1,(n+11)//12) for n in source.size)
    worst = [0.,0.]
    for top in range(0,source.height,th):
        bottom = min(top+th,source.height)
        cols = (source.width+tw-1)//tw
        counts = np.zeros((cols,2))
        for y in range(top,bottom,128):
            box = (0,y,source.width,min(y+128,bottom))
            a,b = source.crop(box),graded.crop(box)
            u,v = np.asarray(a.convert("L")),np.asarray(b.convert("L"))
            x,z = np.asarray(a),np.asarray(b)
            lum = ((u>12)&(v<5)) | ((u<243)&(v>250))
            rgb = (((x>7)&(z<=1)) | ((x<248)&(z>=254))).any(axis=2)
            for i,field in enumerate((lum,rgb)):
                counts[:,i] += np.add.reduceat(field.sum(axis=0),np.arange(0,source.width,tw))
        areas = np.minimum(tw,source.width-np.arange(cols)*tw)*(bottom-top)
        worst = np.maximum(worst,(counts/areas[:,None]).max(axis=0))
    return worst


def resized_trial(content,faces,options,limit):
    probe = content.copy() if max(content.size)<=limit else content.resize(
        tuple(max(1,round(limit*x/max(content.size))) for x in content.size), Image.Resampling.LANCZOS)
    boxes=[]
    geometry=[]
    for l,t,r,b in faces:
        if r<=max(0,l) or b<=max(0,t) or l>=content.width or t>=content.height:
            continue
        # Round bounds outward so small or edge faces still contribute.
        sx,sy=probe.width/content.width,probe.height/content.height
        geometry.append((l*sx,t*sy,r*sx,b*sy))
        boxes.append((max(0,int(l*sx)),max(0,int(t*sy)),
                      min(probe.width,int(np.ceil(r*sx))),min(probe.height,int(np.ceil(b*sy)))))
    for key in ("depth_map","focus_mask"):
        if options.get(key) is not None:
            options[key] = options[key].resize(probe.size)
    options["faces"]=geometry
    return probe,boxes


def native_regions(content, faces, *, with_geometry=False):
    """Up to three distinct faces plus detail, highlight, shadow and saturated patches."""
    w,h=content.size
    thumb=np.asarray(content.resize((48,48)),dtype=np.float32)
    luma=thumb @ np.array([.213,.715,.072],np.float32)
    tiles=luma.reshape(4,12,4,12)
    light=tiles.mean((1,3))
    vivid=np.ptp(thumb,axis=2).reshape(4,12,4,12).mean((1,3))
    targets=[]
    def add(cx,cy):
        x=max(0,min(w-144,round(cx)-72))
        y=max(0,min(h-144,round(cy)-72))
        if not any(abs(x-l)<86 and abs(y-t)<86 for l,t in targets):
            targets.append((x,y))
    for l,t,r,b in sorted(faces,key=lambda f:(f[2]-f[0])*(f[3]-f[1]),reverse=True):
        add((l+r)/2,(t+b)/2)
        if len(targets)==3:
            break
    for field in (tiles.std((1,3)),light,-light,vivid):
        iy,ix=divmod(int(field.argmax()),4)
        add(w*(ix+.5)/4,h*(iy+.5)/4)
    result=[]
    for x,y in targets:
        tile=content.crop((x,y,min(x+144,w),min(y+144,h)))
        boxes=[(max(0,round(l-x)),max(0,round(t-y)),min(tile.width,round(r-x)),min(tile.height,round(b-y)))
               for l,t,r,b in faces if r>x and b>y and l<x+tile.width and t<y+tile.height]
        if with_geometry:
            # Keep full ovals, including feathered edges crossing into a tile.
            geometry=[(l-x,t-y,r-x,b-y) for l,t,r,b in faces]
            result.append((tile,boxes,geometry,(x,y)))
        else:
            result.append((tile,boxes))
    return result
