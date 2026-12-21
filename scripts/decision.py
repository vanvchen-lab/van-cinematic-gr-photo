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
    skin = 0.
    for x,y,r,t in faces:
        region = np.s_[y:t,x:r]
        if not u[region].size:
            continue
        change = (b[region]-v[region][...,None])-(a[region]-u[region][...,None])
        drift = np.mean(np.abs(change))
        dim = np.maximum(0, u[region]-v[region]-22).mean()
        skin = max(skin, .38*max(0,drift-3)+.25*dim+45*lost[region].mean()+.16*max(0,(u[region]-v[region]).mean()-6))
    # Distinguish scene-preserving local contrast from crushed texture.
    def detail(z):
        return sum(np.abs(np.diff(z,axis=k)).mean() for k in (0,1) if z.shape[k]>1)
    loss += 5*max(0,.8-detail(v)/max(1.,detail(u))) if detail(u)>2 else 0
    visible = min(1.,float(np.abs(b-a).mean())/9)
    return dict(range_loss=float(range_loss),palette=float(palette),loss=float(loss),channels=float(channels.mean()),skin=float(skin),visible=visible)


def shortlist(content, scores, render, options, faces=()):
    if next(iter(scores))=='selective':
        return scores
    options = dict(options)
    probe,boxes = resized_trial(content,faces,options,256)
    trials = {}
    adjusted = dict(scores)
    # Admit close alternatives without letting untested options win.
    count = min(10,max(6,sum(v>=max(scores.values())-9 for v in scores.values())))
    for key in list(scores)[:count]:
        photo = render(probe,key,**options)
        d = assess(probe,photo,boxes)
        risk = 2*d['loss']+d['skin']+d['range_loss']+d['palette']
        adjusted[key] = float(np.clip(scores[key]-risk-6*(1-d['visible']),0,100))
        trials[key] = {k:round(float(v),4) for k,v in d.items()}
    # Finalists compete on a small native-resolution region as well. Prioritize
    # faces, otherwise the tile with the highest local contrast.
    if max(content.size)>640 and not any(options.get(k) is not None for k in ("depth_map","focus_mask")):
        if faces:
            x,y,r,b=max(faces,key=lambda p:(p[2]-p[0])*(p[3]-p[1]))
            cx,cy=(x+r)/2,(y+b)/2
        else:
            luma=np.asarray(content.resize((48,48)).convert("L"),float)
            iy,ix=np.unravel_index(luma.reshape(4,12,4,12).std((1,3)).argmax(),(4,4))
            cx,cy=content.width*(ix+.5)/4,content.height*(iy+.5)/4
        x=max(0,min(content.width-160,round(cx)-80))
        y=max(0,min(content.height-160,round(cy)-80))
        tile=content.crop((x,y,min(x+160,content.width),min(y+160,content.height)))
        regions=[(max(0,round(l-x)),max(0,round(t-y)),round(r-x),round(b-y))
                 for l,t,r,b in faces if r>x and b>y and l<x+160 and t<y+160]
        for key in sorted(trials,key=lambda k:-adjusted[k])[:3]:
            out=render(tile,key,**dict(options,vignette=0))
            d=assess(tile,out,regions)
            penalty=min(3.,.3*d["loss"]+.15*d["skin"])
            adjusted[key]=max(0.,adjusted[key]-penalty)
            trials[key]["native_penalty"]=round(penalty,4)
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
        risk = 2*d["loss"]+d["skin"]+d["range_loss"]+d["palette"]
        target = 1.-.18*dense-.08*noisy
        costs[level] = round(risk+18*(level-target)**2+4*(1-d["visible"]),4)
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
    boxes = [tuple(max(0,round(c*probe.size[i%2]/content.size[i%2]))
                   for i,c in enumerate(box)) for box in faces]
    for key in ("depth_map","focus_mask"):
        if options.get(key) is not None:
            options[key] = options[key].resize(probe.size)
    return probe,boxes
