"""Plan bounded outpaint steps and verify the entire chain on each resume."""
import json
import math
import sys
from safeguards import validate


def steps(start,stop):
    if start>=stop:
        return []
    n=max(1,math.ceil(math.log(stop/start)/math.log(1.6)-1e-9))
    result=[]
    while start<stop:
        nxt=min(stop,start+max(1,round(start*.6)),max(start+1,round(start*(stop/start)**(1/n))))
        result.append(nxt)
        start=nxt
        n=max(1,n-1)
    return result


def _unique(pairs):
    obj=dict(pairs)
    if len(obj)!=len(pairs):
        raise ValueError("duplicate expansion metadata key")
    return obj


def read(path):
    if path.stat().st_size>65536:
        raise ValueError("oversized expansion metadata (65536 bytes), reduce strokes or use a mask PNG")
    try:
        data=json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=_unique)
    except RecursionError as exc:
        raise ValueError("nested expansion metadata") from exc
    if not isinstance(data,dict):
        raise ValueError("expected expansion metadata")
    # Earlier jobs omitted the task, the plan, or individual flags.
    # A malformed present flag must never silently disable protection.
    for name in ("plan", "task"):
        if name in data and not isinstance(data[name], dict):
            raise ValueError("invalid expansion " + name)
    settings=data.get("task", {})
    for key in ("protect_source", "deliver_rotate", "rich", "legacy",
                "original_gamut", "auto_strength", "narrow_bands", "finish"):
        if key in settings and type(settings[key]) is not bool:
            raise ValueError("invalid expansion option " + key)
    if "assets" in settings and not isinstance(settings["assets"], dict):
        raise ValueError("invalid expansion assets")
    return data


def append(previous):
    history=previous.get('history',[])
    if not isinstance(history,list) or len(history)>30:
        raise ValueError("invalid expansion history")
    return history+[{k:v for k,v in previous.items() if k not in
                     ('history','files','generation','remaining','state','task','plan')}]


def chain(canvas,meta,formats):
    """Yield child, parent and origin, from newest step back to the source."""
    entries=append(meta)
    for step in reversed(entries):
        if not isinstance(step,dict) or step.get('canvas')!=list(canvas.size):
            raise ValueError("broken expansion chain")
        x,y=step.get('paste_x'),step.get('paste_y')
        right,bottom=step.get('right_px'),step.get('bottom_px',0)
        if any(type(n)!=int or n<0 for n in (x,y,right,bottom)):
            raise ValueError("invalid history coordinates")
        if x+right>=canvas.width or y+bottom>=canvas.height or step.get('ratio')!=meta.get('ratio'):
            raise ValueError("invalid expansion bounds")
        original=canvas.crop((x,y,canvas.width-right,canvas.height-bottom))
        validate(step,original,canvas,meta.get('format'),formats)
        yield canvas,original,x,y
        canvas=original


def history(canvas,meta,formats,check,graded=None):
    """Earlier joins retain their own context and final scaled coordinates."""
    offset_x=offset_y=0
    dest=graded if graded is not None else canvas
    sx,sy=dest.width/canvas.width,dest.height/canvas.height
    original=canvas
    for i,(child,original,x,y) in enumerate(chain(canvas,meta,formats)):
        if i:
            top,left=round(offset_y*sy),round(offset_x*sx)
            bottom,right=round((offset_y+child.height)*sy),round((offset_x+child.width)*sx)
            vertical=original.height!=child.height
            offset,scale,start,width=(offset_y,sy,y,original.height) if vertical else (offset_x,sx,x,original.width)
            local=round((offset+start)*scale)-round(offset*scale)
            end=round((offset+start+width)*scale)-round(offset*scale)
            size=bottom-top if vertical else right-left
            full=child.height if vertical else child.width
            if local>=end or (start and local==0) or (start+width<full and end==size):
                raise ValueError("historical seam lost at requested scale")
            label="history_seam" if graded is not None else "native_history"
            print(f"{label}={i} axis={'y' if vertical else 'x'} span={local},{end}",file=sys.stderr)
            check(dest.crop((left,top,right,bottom)),local,end-local,vertical)
        offset_x+=x
        offset_y+=y
    return original
