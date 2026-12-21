"""Lossless repair audit and local join checks. Never writes an input."""
import argparse
import json
from pathlib import Path
import numpy as np
from PIL import Image


def inspect_repair(before,after,mask,protected=None):
    if before.size!=after.size or mask.size!=before.size or mask.mode!='L':
        raise ValueError("expected aligned photographs and a binary L mask")
    if protected is not None and (protected.size!=mask.size or protected.mode!='L'):
        raise ValueError("invalid protection mask")
    marked=changed=outside=0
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
        changed+=int(np.count_nonzero(delta[region]>=3))
        marked+=int(region.sum())
    if outside:
        raise ValueError(f"changed {outside} pixels outside authorised mark")
    if not 0<marked<before.width*before.height:
        raise ValueError("empty or full-frame mark")
    if changed/marked<.90:
        raise ValueError("residual risk: over 10% of marked pixels unchanged or nearly unchanged")
    return dict(outside=outside,marked=marked,changed=changed,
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
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('before',type=Path)
    p.add_argument('after',type=Path)
    p.add_argument('mask',type=Path)
    p.add_argument('--protected',type=Path)
    args=p.parse_args()
    def load(path,photo):
        with Image.open(path) as raw:
            if path!=args.before and raw.format!='PNG':
                p.error("use PNG for repaired photo and masks")
            return working_rgb(raw,p) if photo else raw.copy()
    try:
        print(json.dumps(inspect_repair(load(args.before,True),load(args.after,True),
              load(args.mask,False),load(args.protected,False) if args.protected else None)))
    except (ValueError,OSError) as exc:
        p.error(str(exc))


if __name__=='__main__':
    main()


def relative_displacement(a,b):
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
    if abs(delta)>=3 and near>floor*1.06 and near-floor>.16:
        return delta,float(near/floor)
    return None
