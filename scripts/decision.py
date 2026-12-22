"""Compare rendered candidates in the final frame, preserving source evidence."""
import json
import sys
import numpy as np
from PIL import Image


def assess(src, out, faces=()):
    a, b = (np.asarray(x, dtype=np.float32) for x in (src, out))
    u, v = (np.asarray(x.convert("L"), dtype=np.float32) for x in (src,out))
    # Only penalize information lost in this rendering. Keep true silhouettes.
    lost = ((u>12)&(v<5)) | ((u<243)&(v>250))
    channels = ((a>7)&(b<=1)) | ((a<248)&(b>=254))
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
    # Suppress a further push on already intense colour. Grey originals and
    # intentional monochrome need no saturation target.
    palette = 0.
    if chroma.mean()>3 and spread.mean()>6:
        muted = np.clip((55-spread.mean())/40,0,1)
        change = chroma.mean()-spread.mean()
        palette += max(0,abs(change-4*muted)-7)*.18
        palette += 18*np.maximum(0,(chroma>210).mean()-(spread>210).mean())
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
        dim = np.maximum(0, u[region]-v[region]-22).mean()
        skin = max(skin, .38*max(0,drift-3)+.25*dim+45*lost[region].mean()+.16*max(0,(u[region]-v[region]).mean()-6))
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
        visible=.38*visible+.62*min(1.,character/8)

    return dict(colour_change=character,cast=cast,separation=float(separation),harmony=float(harmony),modelling=float(modelling),range_loss=float(range_loss),palette=float(palette),loss=float(loss),channels=float(channels.mean()),skin=float(skin),visible=visible)


def render_cost(metrics):
    """Use the same colour and light priorities for recipe and strength."""
    return 2*metrics["loss"]+sum(metrics[k] for k in (
        "skin","range_loss","palette","harmony","modelling","separation","cast"))


def shortlist(content, scores, render, options, faces=()):
    if next(iter(scores))=='selective':
        return scores
    native_options = dict(options,vignette=0)
    options = dict(options)
    probe,boxes = resized_trial(content,faces,options,256)
    trials = {}
    adjusted = dict(scores)
    # Admit close alternatives without letting untested options win.
    count = min(10,max(6,sum(v>=max(scores.values())-9 for v in scores.values())))
    for key in list(scores)[:count]:
        photo = render(probe,key,**options)
        d = assess(probe,photo,boxes)
        risk = render_cost(d)
        adjusted[key] = float(np.clip(scores[key]-risk-10*(1-d['visible']),0,100))
        trials[key] = {k:round(float(v),4) for k,v in d.items()}
    # At native scale assess colour before optical blur. Trial-size renders above
    # include the actual blur; cropped tiles have no valid convolution context.
    for effect in ("depth_map","focus_mask"):
        native_options.pop(effect,None)
    if max(content.size)>640:
        samples=native_regions(content,faces)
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
            for tile,regions in samples:
                out=render(tile,key,**native_options)
                d=assess(tile,out,regions)
                risks.append(.30*d["loss"]+.15*d["skin"]+.08*d["palette"]+.12*d["modelling"])
            penalty=min(3.,.6*max(risks)+.4*sum(risks)/len(risks))
            adjusted[key]=max(0.,adjusted[key]-penalty)
            trials[key].update(native_penalty=round(penalty,4),native_regions=len(samples))
    # An unrendered candidate must never win by avoiding evaluation.
    best = sorted(trials,key=lambda k:-adjusted[k])
    print('trials='+json.dumps(trials),file=sys.stderr)
    print('chosen='+best[0],file=sys.stderr)
    # Keep preview fit values monotone even if the rendered set incurred loss.
    for key in list(scores)[len(best):]:
        adjusted[key] = min(adjusted[best[-1]],adjusted[key])
    return {k:adjusted[k] for k in best+list(scores)[len(best):]}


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
                extremes=round(float(((u<6)|(u>249)).mean()),4))


def tune(content,key,render,options,faces):
    quality = source_quality(content)
    noisy = min(1., max(0., (quality["noise"]-2)/7, (quality["block"]-2)/10))
    dense = min(1.,quality["vivid"]*4+quality["extremes"]*2)
    opts = dict(options)
    grain = float(opts.get("grain_scale",1.))
    if noisy:
        grain = round(grain*(1-.75*noisy),6)
    opts["grain_scale"] = grain
    probe,boxes = resized_trial(content,faces,opts,384)
    costs = {}
    for level in (.70,.85,1.,1.10,1.20):
        opts["strength"] = level
        d = assess(probe,render(probe,key,**opts),boxes)
        risk = render_cost(d)
        target = 1.10-.23*dense-.12*noisy
        costs[level] = round(risk+24*(level-target)**2+7*(1-d["visible"]),4)
    level = min(costs,key=costs.get)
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
    for l,t,r,b in faces:
        if r<=max(0,l) or b<=max(0,t) or l>=content.width or t>=content.height:
            continue
        # Round bounds outward so small or edge faces still contribute.
        sx,sy=probe.width/content.width,probe.height/content.height
        boxes.append((max(0,int(l*sx)),max(0,int(t*sy)),
                      min(probe.width,int(np.ceil(r*sx))),min(probe.height,int(np.ceil(b*sy)))))
    for key in ("depth_map","focus_mask"):
        if options.get(key) is not None:
            options[key] = options[key].resize(probe.size)
    return probe,boxes


def native_regions(content, faces):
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
        result.append((tile,boxes))
    return result
