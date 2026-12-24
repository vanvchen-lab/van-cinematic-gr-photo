"""Saliency, protected regions and composition scoring."""
import math
import numpy as np
from PIL import Image, ImageFilter
from photo_config import COMPOSITION

def _bands(strips, length):
    """Require a change across several lanes, stronger than nearby slopes."""
    n, width, _ = strips.shape
    lanes = np.stack([part.mean(1) for part in
                      np.array_split(strips, min(width, 8), axis=1)], axis=1)
    radius = max(1, n // 24)
    prefix = np.concatenate([np.zeros_like(lanes[:1]), lanes.cumsum(0)])
    i = np.arange(radius, n - radius + 1)
    delta = abs(prefix[i+radius] - 2*prefix[i] + prefix[i-radius]).mean(2) / radius
    strength = np.median(delta, axis=1)
    # A gradual sky gradient has nearly constant slope on both sides.
    nearby = np.pad(strength, radius, mode="edge")
    peak = strength - .5*(nearby[:-2*radius] + nearby[2*radius:])
    cuts = [0, n]
    for k in np.argsort(-peak, kind="stable"):
        if peak[k] < 9 or len(cuts) == 5:
            break
        if strength[k] >= 14 and min(abs(i[k]-c) for c in cuts) >= .14*n:
            cuts.append(int(i[k]))
    return np.array(sorted(cuts)) * length / n


def _attention(thumb, length):
    """Return strip mass and saliency continuing across each possible cut."""
    rgb = np.asarray(thumb, dtype=np.float32)
    scale = max(thumb.size) / 512
    def blur(radius):
        return np.asarray(thumb.filter(ImageFilter.GaussianBlur(max(.6, radius*scale))),
                          dtype=np.float32)
    fine, broad = blur(3), blur(12)
    # Suppress fine grain and give coherent interiors weight alongside contours.
    local = np.maximum(abs(rgb-fine)-2, 0) + .65*abs(fine-broad)
    global_diff = abs(fine-rgb.mean((0,1), dtype=np.float64))
    energy = (local + .08*global_diff).mean(2)
    # Rare, vivid details (a distant jacket, signal or flower) can have
    # little luminance contrast. Use broad colour to reject pixel noise.
    vivid=np.ptp(fine,axis=2)
    contrast=np.maximum(vivid-np.ptp(broad,axis=2),0)
    rarity=np.clip(1.-(vivid>88).mean()/.35,0,1)
    energy += .22*rarity*contrast*np.clip((vivid-48)/80,0,1)
    # Real highlights in a low-key scene can have very soft boundaries.
    # Count positive contrast at two radii only; no pixels are relit.
    light = .299*fine[...,0]+.587*fine[...,1]+.114*fine[...,2]
    dark = float(np.clip((90.-np.median(light))/48.,0.,1.))
    if dark:
        surround = .299*broad[...,0]+.587*broad[...,1]+.114*broad[...,2]
        contrast = np.clip(light-surround-4.,0.,44.)
        energy += .23*dark*contrast*np.clip((light-76.)/92.,0.,1.)
    mass = energy.sum(1, dtype=float)
    # Measure overlap on opposite sides, excluding the original outer edges.
    n = len(mass)
    d = max(1, round(n*.012))
    crossing = np.zeros(n+1)
    crossing[d:n-d+1] = np.minimum(energy[:n-2*d+1], energy[2*d-1:]).sum(1)
    # Fine texture running through the cut (hair, branches, lettering) can
    # disappear from the overlap term when the two samples are out of phase.
    if rgb.shape[1] > 1:
        texture = abs(np.diff(rgb, axis=1)).mean((1,2))
        smoothed = np.convolve(np.pad(texture, d, mode="edge"),
                               np.ones(2*d)/(2*d), mode="valid")
        crossing += .75 * np.minimum(smoothed / max(3., texture.mean()), 3) * mass.mean()
    crossing[1:d] = crossing[d]
    crossing[n-d+1:n] = crossing[n-d]
    crossing[0] = crossing[-1] = 0
    return mass, crossing, _bands(rgb, length)


def _subject_context(starts, span, length, left, right, edges, integral):
    """Evaluate both sides of a subject, in the coordinate system of its locks.

    Give an occupied narrow margin enough room for a contour or a prop.
    The target shrinks when the locks leave little room. A full-width
    subject or an existing source edge never demands artificial padding.
    """
    space = max(0., span-(right-left))
    target = min(.115*span, .43*space)
    if target < 2:
        return np.zeros(len(starts))
    def margin(distance, available, sign, anchor):
        goal = min(target, available)
        if goal < 2:
            return np.ones(len(starts))
        area = abs(np.interp(anchor+sign*goal, edges, integral) -
                   np.interp(anchor, edges, integral))
        typical = max(1., integral[-1]*goal/length)
        need = goal*(.76+.24*np.clip(area/typical,0.,1.))
        return np.clip(distance/need, 0., 1.)
    return np.minimum(margin(left-starts, left, -1, left),
                      margin(starts+span-right, length-right, 1, right))


def mirror_quality(thumb, starts, length, span):
    """Paired lanes around each feasible centre, independent of travel axis."""
    # Compare low-frequency shapes, not individual leaves, grain or JPEG noise.
    n=min(256,thumb.height)
    if span*n/length<24 or thumb.width<12:
        return np.zeros(len(starts))
    lanes=np.asarray(thumb.convert("L").resize((16,n),Image.Resampling.BOX),np.float32)
    # Bound work on very long panoramas. Interpolate to native crop positions.
    probes=np.linspace(starts[0],starts[-1],min(n*2,len(starts)))
    rows=((probes[:,None]+(np.arange(48)+.5)*span/48)*n/length).astype(int)
    data=lanes[rows]
    data-=data.mean(axis=1,keepdims=True)
    a,b=data[:,:24],data[:,47:23:-1]
    power=(a*a+b*b).mean(axis=(1,2))
    agreement=2*(a*b).mean(axis=(1,2))/np.maximum(1,power)
    # Require several lanes with structure on both sides; ignore empty skies.
    support=((a*a).mean(1)>80)&((b*b).mean(1)>80)
    quality=np.maximum(0,agreement)*np.minimum(1,support.mean(1)*2)
    return np.interp(starts,probes,quality)


class CropConflict(ValueError):
    """Required regions cannot share a single crop."""


def choose(im, ratio, boxes, focal=None, *, report=None, faces=(), direction=None, eyes=(), layers=None):
    w, h = im.size
    if focal is not None:
        l, t, r, b = focal
        if not (0 <= l < r <= w and 0 <= t < b <= h):
            raise ValueError("invalid --focal-rect for corrected input")
    if w == round(h * ratio) or h == round(w / ratio):
        if report is not None:
            report.clear()
            report.update(axis=None, bands=[], cut_risk=[0., 0.], reasons=[], retained=1., review=False, suggest="keep")
        return (0, 0, w, h)
    axis = 0 if w > h * ratio else 1
    length = im.size[axis]
    span = max(1, int(h * ratio)) if axis == 0 else max(1, int(w / ratio))
    travel = length - span
    low = max([0] + [b[axis + 2] - span for b in boxes])
    high = min([travel] + [b[axis] for b in boxes])
    if low > high:
        raise CropConflict("protected regions cannot fit; start outpaint-canvas")

    # Keep the travel axis vertical before Pillow rounds each resize pass.
    thumb = im.copy() if axis == 1 else im.transpose(Image.Transpose.TRANSPOSE)
    thumb.thumbnail((512, 512), Image.Resampling.BILINEAR)
    mass, crossing, cuts = _attention(thumb, length)
    edges = np.linspace(0, length, len(mass) + 1)
    integral = np.r_[0, mass.cumsum()]
    starts = np.arange(low, high + 1)
    score = np.interp(starts + span, edges, integral) - np.interp(
        starts, edges, integral
    )
    retained = score / integral[-1] if integral[-1] else np.ones_like(score)
    # Compare crossing energy with a typical retained strip, cap outliers.
    reference = max(1., integral[-1] / len(mass))
    risks = [np.interp(pos, edges, crossing) / reference
             for pos in (starts, starts+span)]
    # An unavoidable texture floor should not reward snapping to an outer edge.
    # Keep absolute risks for review, even when every candidate is risky.
    floor = crossing[1:-1].min() / reference if len(mass) > 1 else 0.
    score -= .025 * integral[-1] * sum(np.clip(r - floor, 0, 4) for r in risks)
    # Saturate each band's reward once it has meaningful space in the crop.
    coverage = []
    if len(cuts) > 2:
        for left, right in zip(cuts, cuts[1:]):
            visible = np.maximum(0, np.minimum(starts+span, right) - np.maximum(starts, left))
            fraction = visible / min(right-left, span)
            coverage.append(fraction)
            score += .075 * integral[-1] * np.minimum(1, fraction / .24)
        score += .22 * integral[-1] * np.minimum(1, np.minimum.reduce(coverage) / .15)
    # Soft edge penalty and thirds rewards only within feasible starts.
    for a, b, weight in (
        (0, 0.08, -0.22),
        (0.92, 1, -0.22),
        (0.26, 0.41, 0.08),
        (0.59, 0.74, 0.08),
    ):
        score += weight * (
            np.interp(starts + b * span, edges, integral)
            - np.interp(starts + a * span, edges, integral)
        )
    score -= max(1, integral[-1]) * COMPOSITION["center_penalty"] * ((starts - travel / 2) / travel) ** 2
    if boxes:
        # Prefer breathing room at newly cut borders. Never require space
        # beyond an existing edge. A small subject can also anchor a third.
        left = min(b[axis] for b in boxes)
        right = max(b[axis+2] for b in boxes)
        headroom = np.where(starts==0,1.,(left-starts)/span)
        trailing = np.where(starts==travel,1.,(starts+span-right)/span)
        balance = np.minimum(headroom,trailing)
        norm = max(1.,integral[-1])
        score -= .105*norm*np.maximum(0,1-balance/.065)**2
        if right-left < .52*span and not (faces and direction and axis==0):
            anchor = ((left+right)/2-starts)/span
            deviation = np.minimum(abs(anchor-1/3),abs(anchor-2/3))
            score += .025*norm*np.exp(-(deviation/.12)**2)
            if axis==0 and not direction and right-left < .25*span:
                # Distinguish quiet space from busy partial objects. This
                # only orders already feasible crops; hard boxes still win.
                clutter = np.abs(np.diff(np.asarray(thumb.convert("L"),dtype=float),axis=0))
                if clutter.size:
                    density = np.minimum(1.,clutter.mean(1)/15.)
                    quiet = np.r_[0.,np.cumsum(1.-density)]
                    xs = np.linspace(0,length,len(quiet))
                    air = lambda a,b: (np.interp(b,xs,quiet)-np.interp(a,xs,quiet))
                    wing = np.maximum(air(starts,left),air(right,starts+span))
                    weight = np.clip(wing*length/(len(density)*span),0.,.62)
                    score += .036*norm*weight*np.exp(-(deviation/.16)**2)
    if faces and boxes and axis==1:
        eye = np.median(eyes or [t+.43*(b-t) for l,t,r,b in faces])
        height = (eye-starts)/span
        # Relax the eye line toward the centre as a head fills the frame.
        fill=max(b-t for l,t,r,b in faces)/span
        eye_line=.35+.075*np.clip((fill-.36)/.55,0,1)
        score += .105*norm*np.exp(-((height-eye_line)/.13)**2)
    if direction and boxes and axis==0:
        cluster=faces or boxes
        anchor=(min(b[0] for b in cluster)+max(b[2] for b in cluster))/2
        location=(anchor-starts)/span
        # Reserve a quarter of available negative space behind a close face.
        # A small subject can still take a full thirds offset.
        width=max(b[2] for b in cluster)-min(b[0] for b in cluster)
        shift=min(.14,.25*max(0.,1-width/span))
        target=.5-shift if direction=="right" else .5+shift
        score += .145*norm*np.exp(-((location-target)/.17)**2)
    if layers is not None:
        # Reward coverage of far, middle and near layers within the feasible set.
        q=np.percentile(layers,[30,70])
        if q[1]-q[0]>1e-5:
            labels=np.digitize(layers,q)
            for level in range(3):
                mass=(labels==level).sum(axis=axis)
                cdf=np.r_[0,mass.cumsum()]/max(1,mass.sum())
                bounds=np.linspace(0,length,len(cdf))
                kept=np.interp(starts+span,bounds,cdf)-np.interp(starts,bounds,cdf)
                score+=.025*max(1,integral[-1])*np.minimum(1,kept*length/span)
    symmetry=np.zeros(len(starts))
    baseline=int(score.argmax())
    # Only refine near ties. Do not sacrifice a visible layer, a protected
    # margin, or a clean cut merely to meet a geometric rule.
    peak=np.maximum.reduce(risks)
    safe=(retained>=retained[baseline]-.012)&(peak<=peak[baseline]+.04)
    for fraction in coverage:
        safe &= fraction>=min(.075,fraction[baseline])
    if focal is None and len(starts)>1:
        if not boxes and not faces:
            symmetry=mirror_quality(thumb,starts,length,span)
            score+=.145*integral[-1]*np.clip((symmetry-.64)/.30,0,1)*safe
            if len(cuts)==3:
                at=(cuts[1]-starts)/span
                gap=np.minimum(abs(at-1/3),abs(at-2/3))
                score+=.042*integral[-1]*np.exp(-(gap/.105)**2)*safe
        elif boxes and faces and axis==0 and not direction:
            # With no common gaze, balance the group rather than giving
            # one person all the available negative space.
            left_face=min(f[0] for f in faces)
            right_face=max(f[2] for f in faces)
            # Fade out the thirds bias progressively as a cluster fills
            # the frame. Keep all existing retention and border guards.
            fill=(right_face-left_face)/span
            group_weight=np.clip((fill-.25)/.26,0,1)
            if group_weight:
                centre=((left_face+right_face)/2-starts)/span
                room=balance>=min(.065,balance[baseline])
                score+=.070*group_weight*norm*np.exp(-((centre-.5)/.11)**2)*safe*room
    if focal is None and len(starts)>1:
        # Near-equivalent crops may cut one very busy edge. Prefer the
        # quieter worst edge, never sacrificing a protected margin.
        old=int(score.argmax())
        quieter=np.clip(peak[old]-peak,0,2)
        valid=safe & (retained>=retained[old]-.006)
        if boxes:
            valid &= balance>=min(.065,balance[old])
        score += .024*integral[-1]*quieter*valid
        if boxes and integral[-1] and span*len(edges)/length >= 32:
            # Rerank nearby crops only after all hard boxes fit. A new
            # margin must not sacrifice an existing layer or leading room.
            old = int(score.argmax())
            context = _subject_context(starts,span,length,left,right,edges,integral)
            gain = context-context[old]
            keep = (safe & (gain > .075) & (np.abs(starts-starts[old]) <= .082*span)
                    & (retained >= max(min(.55,retained[old]),retained[old]-.010)) & (peak <= min(max(1.6,peak[old]),peak[old]+.020))
                    & (score >= score[old]-.042*norm))
            for fraction in coverage:
                keep &= fraction >= min(.15,fraction[old])
            if axis==1:
                # A top edge may contain small lettering, a raised hand or
                # a skyline. Never take extra headroom away to pad the feet.
                keep &= starts <= starts[old]
            if faces and axis==1:
                keep &= abs(height-eye_line) <= abs(height[old]-eye_line)+.022
            if direction and axis==0:
                keep &= abs(location-target) <= abs(location[old]-target)
            # Do not create a second cut if the previous crop used an
            # original outer margin, or move when a layer is already missing.
            if (starts[old] not in (0,travel)
                    and all(f[old] >= .10 for f in coverage)):
                score += .055*norm*gain*keep
    # Final review of a near-tie: if the winning crop cuts a busy
    # edge, try a nearby clean candidate. Do not erase a layer, lose
    # headroom or turn a one-sided cut into a two-sided one. All starts
    # already respect hard locks. Never rerank a user-specified focus.
    if focal is None and len(starts)>1 and integral[-1]>0:
        old=int(score.argmax())
        if peak[old]>1.6:
            margin=abs(starts-starts[old])
            valid=(safe & (peak<=1.56) & (peak<=peak[old]-.15)
                   & (margin<=.045*span) & (retained>=retained[old]-.005)
                   & (score>=score[old]-.018*integral[-1]))
            if starts[old] in (0,travel):
                valid &= (starts==0)|(starts==travel)
            for fraction in coverage:
                valid &= fraction>=min(.15,fraction[old])
            if boxes:
                valid &= balance>=min(.065,balance[old])
            if boxes and faces and axis==1:
                valid &= abs(height-eye_line)<=abs(height[old]-eye_line)+.012
            if boxes and direction and axis==0:
                valid &= abs(location-target)<=abs(location[old]-target)
            score += .019*integral[-1]*valid
    if focal is not None:
        # Allow at most 0.5% of total saliency loss. Break coverage ties by score.
        eligible = score >= score.max() - .005 * max(1, integral[-1])
        overlap = np.maximum(0, np.minimum(starts + span, focal[axis+2])
                             - np.maximum(starts, focal[axis]))
        score[overlap < overlap[eligible].max()] = -np.inf
        score[~eligible] = -np.inf
    best = score.argmax()
    start = int(starts[best])
    if report is not None:
        alternatives = []
        for idx in np.argsort(-score,kind="stable"):
            offset = int(starts[idx])
            if not np.isfinite(score[idx]):
                break
            if all(abs(offset-x) >= max(1,.10*span) for x in alternatives):
                alternatives.append(offset)
            if len(alternatives)==5:
                break
        reasons = []
        if retained[best] < .55:
            reasons.append("saliency")
        if any(f[best] < .10 for f in coverage):
            reasons.append("layer")
        if any(r[best] > 1.6 for r in risks):
            reasons.append("cut")
        if focal is not None and overlap[best] < focal[axis+2]-focal[axis]:
            reasons.append("focal")
        # A feasible box may still sit flush against a newly cut edge.
        margin = max(1, round(span*.015))
        if any((start > 0 and box[axis]-start < margin) or
               (start < travel and start+span-box[axis+2] < margin) for box in boxes):
            reasons.append("tight")
        review = bool(reasons)
        report.clear()
        report.update(axis="xy"[axis], symmetry=round(float(symmetry[best]),3),
            aesthetic_shift=int(starts[best]-starts[baseline]) if focal is None else 0, reasons=reasons, alternatives=alternatives,
            cut_risk=[round(float(r[best]), 3) for r in risks], bands=[
            [round(l), round(r), max(0, min(start+span, round(r))-max(start, round(l)))]
            for l, r in zip(cuts, cuts[1:])],
            retained=round(float(retained[best]), 4), review=review,
            suggest="pad/outpaint" if review else "crop")
    return (start, 0, start + span, h) if axis == 0 else (0, start, w, start + span)


def structure_risk(im,rect,report):
    """Protect broad, spatially coherent content when object detectors are silent."""
    if not report.get("axis"):
        return None
    axis=int(report["axis"]=="y")
    n=im.size[axis]
    span=rect[axis+2]-rect[axis]
    if span>=.88*n:
        return None
    if "layer" in report["reasons"] and len(report["bands"])>=3:
        return "layer"
    # Measure coherent colour structure, suppressing one-pixel noise. On
    # a smooth sky or flat wall losing area alone does not imply damage.
    sample=im.resize((96,96),Image.Resampling.BOX).filter(ImageFilter.GaussianBlur(1.4))
    a=np.asarray(sample,np.float32)
    if axis==0:
        a=a.transpose(1,0,2)
    if np.mean(a.std(axis=(0,1)))<10:
        return None
    if report["retained"]<.55 and max(report["cut_risk"])>.8:
        return "saliency"
    # A cut through a bounded shape typically spans two or more transitions
    # across the boundary. A straight horizon or gentle gradient need not.
    for position in (rect[axis],rect[axis+2]):
        if not 0<position<n:
            continue
        k=round(position*96/n)
        strip=a[max(0,k-2):k+3].mean(axis=0)
        strong=(abs(strip[4:]-strip[:-4]).mean(axis=1)>22).nonzero()[0]
        if (len(strong)>1 and strong[-1]-strong[0]>=18
                and (report["retained"]<.69 or report["cut_risk"][int(position==rect[axis+2])]>=1.45)):
            return "edge"
    return None
