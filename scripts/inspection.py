"""Lossless repair audit and local join checks. Never writes an input."""
import json
from pathlib import Path
import numpy as np
from PIL import Image


def inspect_repair(before,after,mask,protected=None):
    if before.size!=after.size or mask.size!=before.size or mask.mode!='L':
        raise ValueError("expected aligned photographs and a binary L mask")
    if protected is not None and (protected.size!=mask.size or protected.mode!='L'):
        raise ValueError("invalid protection mask")
    marked=changed=outside=weak=0
    for y in range(0,before.height,192):
        box=(0,y,before.width,min(before.height,y+192))
        area=np.asarray(mask.crop(box))
        if ((area!=0)&(area!=255)).any():
            raise ValueError("supply binary mark footprint")
        region=area==255
        if protected is not None and np.any(region & (np.asarray(protected.crop(box))>0)):
            raise ValueError("repair overlaps protected subject")
        delta=np.abs(np.asarray(before.crop(box),np.int16)-np.asarray(after.crop(box))).max(2)
        outside+=int(np.count_nonzero(delta[~region]))
        weak+=int(np.count_nonzero(delta[region]<=5))
        changed+=int(np.count_nonzero(delta[region]>=3))
        marked+=int(region.sum())
    if outside:
        raise ValueError(f"changed {outside} pixels outside authorised mark")
    if not 0<marked<before.width*before.height:
        raise ValueError("empty or full-frame mark")
    if changed/marked<.90:
        raise ValueError("residual risk: over 10% of marked pixels unchanged or nearly unchanged")
    share = marked/(before.width*before.height)
    warnings = []
    if share>.10:
        warnings.append("large_mask")
    if weak>.90*marked:
        warnings.append("low_change")
    return dict(outside=outside,marked=marked,changed=changed,mask_share=share,warnings=warnings,
                review="Inspect lettering, contours and repaired texture at 100%")


def boundary_flags(canvas,k,space):
    """Compare the two sides in small bands. Report hypotheses for inspection."""
    n=min(96,space,k,canvas.width-k)
    if n<32 or canvas.height<40:
        return []
    flags=set()
    for y in range(0,canvas.height-39,64):
        box=(k-n,y,k+n,min(y+96,canvas.height))
        rgb=np.asarray(canvas.crop(box),dtype=np.float32)
        left,right=np.split(rgb,2,axis=1)
        gap=(left.mean((0,1))-right.mean((0,1)))
        edge=left[:,-5:].mean((0,1))-right[:,:5].mean((0,1))
        if np.mean(abs(gap))>26 and np.mean(abs(edge))>18 and gap@edge>0:
            flags.add('light')
        if np.ptp(gap)>28 and np.ptp(edge)>18 and gap@edge>0:
            flags.add('cast')
        a,b=(z.mean(2) for z in (left,right))
        for label,c in (('repeat',b),('mirror',b[:,::-1])):
            # Compare high frequency detail to avoid reporting a flat sky.
            x,z=np.diff(a,axis=0),np.diff(c,axis=0)
            if (min(x.std(),z.std())>5 and np.mean(abs(x-z))<1.2
                    and np.mean(abs(np.diff(a,axis=1)))>2):
                flags.add(label)
    return sorted(flags)


def main():
    from cinematic_frame import working_rgb
    from cli import CommandParser
    from colour_io import check_alignment_metadata
    from photo_input import open_photo
    p=CommandParser(description=__doc__)
    p.add_argument('before',type=Path)
    p.add_argument('after',type=Path)
    p.add_argument('mask',type=Path)
    p.add_argument('--protected',type=Path)
    args=p.parse_args()
    def load(path,photo):
        with (open_photo(path) if path == args.before else Image.open(path)) as raw:
            if (path!=args.before or not photo) and raw.format!='PNG':
                p.error("use PNG for repaired photo and masks")
            if not photo:
                check_alignment_metadata(raw)
            return working_rgb(raw,p) if photo else raw.copy()
    try:
        print(json.dumps(inspect_repair(load(args.before,True),load(args.after,True),
              load(args.mask,False),load(args.protected,False) if args.protected else None)))
    except (ValueError,OSError) as exc:
        p.error(str(exc))


if __name__=='__main__':
    main()


def detail_displacement(a, b):
    """Confirm a shift from local texture when broad colour is uninformative.

    Require matching slopes on both sides and a distinct cross-boundary
    peak at two widths. A single edge or weak flat-field noise is not
    enough. Never move any pixels or accept a previously rejected join.
    """
    if len(a) < 240 or min(a.shape[1], b.shape[1]) < 2:
        return None

    def detail(pair):
        light = pair.mean(2)
        delta = light[2:] - light[:-2]
        return delta / np.sqrt(36. + delta*delta)

    def curve(x, y):
        rows = np.lib.stride_tricks.sliding_window_view(y, 17)
        core = x[8:-8]
        norm = np.sqrt((core*core).sum() * (rows*rows).sum(0))
        return (core[:, None]*rows).sum(0) / np.maximum(4., norm)

    left = detail(a[:, -2:])
    right = detail(b[:, :2])
    x, y = left[:, 1], right[:, 0]
    if min(x@x, y@y) < 10:
        return None
    across = curve(x, y)
    peak = int(across.argmax())
    if abs(peak-8) < 3 or across[peak] < max(.14, 5.5 / np.sqrt(len(x)-16)):
        return None
    before = curve(left[:, 0], x)
    after = curve(y, right[:, 1])
    l, r = int(before.argmax()), int(after.argmax())
    if max(abs(l-8), abs(r-8), abs(l-r)) > 1 or min(before[l], after[r]) < .12:
        return None
    expected = int((before+after).argmax())
    if abs(expected-8) > 1 or abs(peak-expected) < 4:
        return None
    near = across[expected-1:expected+2].max()
    if across[peak]-near < .06:
        return None
    wide = curve(left.mean(1), right.mean(1))
    if abs(int(wide.argmax())-peak) > 1 or wide.max() < .08:
        return None
    return peak-expected, float((1.-near)/max(.001, 1.-across[peak]))



def _perspective_motion(a, b, pair, expected):
    """Check a disputed shift against the observed four-column parallax.

    Use an independent long baseline on each side, then compare the
    actual cross-edge match against the common slope. On an oblique
    roofline the local minimum can flip between zero and the true slope.
    """
    if len(a)<240 or min(a.shape[1],b.shape[1])<5:
        return None
    # Only pay for the extra test on an ambiguous, low-texture join.
    if min(pair)>4. or abs(expected-8)>1:
        return None
    def long_motion(x,y,projected=None):
        x=x.mean(1)[32:-32]
        y=y.mean(1)
        # Capped differences retain contours without letting one pixel
        # determine the common angle of the whole structure.
        def score(k):
            return np.minimum(np.abs(x-y[32+k:len(y)-32+k]),24).mean()
        if projected is not None:
            top=min(range(projected-2,projected+3),key=score)
            return top if score(top)<score(0) else 0
        coarse=min(range(-28,29,4),key=score)
        if abs(coarse)<8:
            return 0
        target=min(range(coarse-2,coarse+3),key=score)
        return target if score(target)<.99*score(0) else 0
    left=long_motion(a[:,-5], a[:,-1])
    if abs(left)<10:
        return None
    right=long_motion(b[:,0],b[:,4])
    if abs(left-right)>2:
        return None
    offset=int(np.rint((left+right)/8.))
    if abs(offset)>7:
        return None
    # Reject curvature and repeating details. A second baseline on
    # either side has to predict the same slope at a different scale.
    for x,y in ((a[:,-4],a[:,-1]),(b[:,0],b[:,3])):
        shorter=long_motion(x,y,round(.375*(left+right)))
        if abs(shorter-.375*(left+right))>1.5:
            return None
    return 8+offset


def relative_displacement(a,b,*,explain=False):
    """Compare cross-boundary motion to both local slopes in textured photographs."""
    if len(a)<240 or min(a.shape[1],b.shape[1])<2:
        return None
    def errors(x,y):
        return np.array([np.minimum(abs(x[8:-8]-y[8+i:len(x)-8+i]),24).mean()
                         for i in range(-8,9)])
    left=errors(a[:,-2],a[:,-1])
    right=errors(b[:,0],b[:,1])
    if abs(left.argmin()-right.argmin())>1:
        return None
    local=.5*(left+right)
    expected=local.argmin()
    pair=errors(a[:,-1],b[:,0])
    best=pair.argmin()
    delta=int(best-expected)
    near=pair[max(0,expected-1):expected+2].min()
    # Small improvements on a flat field are not evidence of translation.
    floor=max(.75,pair[best],local[expected])
    detected = abs(delta)>=3 and near>floor*1.06 and near-floor>.16
    # A long, shallow line can give mutually inconsistent one-column
    # minima. Require agreement over four columns on *both* sides. A
    # change of slope alone cannot explain an independent displacement.
    if detected or (pair[best] < 4 and abs(delta)<=1):
        geometry = _perspective_motion(a,b,pair,expected)
        if geometry is not None:
            projected = pair[geometry-1:geometry+2].min()
            if detected and abs(best-geometry)<=1:
                return (delta,float(near/floor),True) if explain else None
            if abs(best-geometry)>=4 and projected>floor*1.10 and projected-floor>.23:
                delta,near,detected=int(best-geometry),projected,True
    if detected:
        result=delta,float(near/floor)
        return (*result,False) if explain else result
    return None
