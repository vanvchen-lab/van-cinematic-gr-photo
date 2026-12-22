"""Split a verified canvas into overlapping edge tiles. Join only generated pixels."""
import argparse
import json
import tempfile
from pathlib import Path
import numpy as np
from PIL import Image, ImageChops
from expansion import read
from colour_io import working_rgb, SRGB_BYTES
from safeguards import budget, digest, narrow_bands, staged, validate
from photo_config import FORMATS
from seams import require_seams


def pieces(length, limit, overlap):
    if not (256 <= limit <= 4096 and 16 <= overlap <= limit//3):
        raise ValueError("use tile size 256..4096 and overlap 16..size/3")
    if length<=limit:
        return [(0,length)]
    n=(length-overlap+limit-overlap-1)//(limit-overlap)
    offsets=[round(i*(length-overlap)/n) for i in range(n+1)]
    return [(l,r+overlap) for l,r in zip(offsets,offsets[1:])]


def layout(canvas, meta, size, overlap):
    if list(canvas.size)!=meta.get('canvas') or digest(canvas)!=meta.get('canvas_sha256'):
        raise ValueError('canvas does not match metadata')
    x,y=meta['paste_x'],meta['paste_y']
    w,h=meta['original']
    if any(type(k)!=int or k<0 for k in (x,y,w,h)) or min(w,h)<1 or x+w>canvas.width or y+h>canvas.height:
        raise ValueError('invalid protected area')
    if digest(canvas.crop((x,y,x+w,y+h)))!=meta['sha256']:
        raise ValueError('protected centre mismatch')
    vertical=h!=canvas.height
    if vertical==(w!=canvas.width):
        raise ValueError('expected exactly one expansion axis')
    if vertical:
        canvas=canvas.transpose(Image.Transpose.TRANSPOSE)
        x,w=y,h
    plan=[]
    for side,edge,width in [('L',x,x),('R',x+w,canvas.width-x-w)]:
        if not width:
            continue
        if width+overlap>size:
            raise ValueError('edge too wide for context, use a larger tile or smaller expansion step')
        context=min(w,size-width)
        left=0 if side=='L' else edge-context
        right=edge+context if side=='L' else canvas.width
        for i,(t,b) in enumerate(pieces(canvas.height,size,overlap)):
            plan.append((f'{side}{i:04}',(left,t,right,b),width,i))
    return canvas,vertical,plan


def rotate(image,vertical):
    return image.transpose(Image.Transpose.TRANSPOSE) if vertical else image


def split(canvas,meta,folder,size,overlap):
    work,v,plan=layout(canvas,meta,size,overlap)
    if folder.exists():
        raise ValueError('choose a new tile directory')
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        d=Path(tmp)/'tiles'
        d.mkdir()
        for name,box,width,_ in plan:
            tile=work.crop(box)
            mask=Image.new('L',tile.size)
            l=0 if name.startswith('L') else tile.width-width
            mask.paste(255,(l,0,l+width,tile.height))
            rotate(tile,v).save(d/(name+'.png'),icc_profile=SRGB_BYTES)
            rotate(mask,v).save(d/(name+'_mask.png'))
        (d/'tiles.json').write_text(json.dumps(dict(size=size,overlap=overlap,
            canvas=meta['canvas_sha256'],count=len(plan))),encoding='utf-8')
        d.rename(folder)
    return len(plan)


def join(canvas,meta,folder,dest):
    config=read(folder/'tiles.json')
    if config['canvas']!=meta['canvas_sha256']:
        raise ValueError('wrong tile set')
    size,overlap=config['size'],config['overlap']
    if type(size)!=int or type(overlap)!=int:
        raise ValueError('invalid tile settings')
    base,v,plan=layout(canvas,meta,size,overlap)
    if config.get('count')!=len(plan):
        raise ValueError('tile count does not match layout')
    result=base.copy()
    if dest.exists() or dest.is_symlink() or dest.suffix.lower()!='.png':
        raise ValueError('choose a new PNG output')
    for name,box,width,i in plan:
        l,t,r,b=box
        with Image.open(folder/(name+'_generated.png')) as raw:
            expected=(b-t,r-l) if v else (r-l,b-t)
            if raw.format!='PNG' or raw.mode!='RGB' or raw.size!=expected or raw.getexif().get(274,1)!=1:
                raise ValueError('expected aligned sRGB RGB PNG for '+name)
            if getattr(raw,'is_animated',False):
                raise ValueError('expected a single frame for '+name)
            tile=rotate(working_rgb(raw),v)
            a=0 if name.startswith('L') else tile.width-width
            part=tile.crop((a,0,a+width,tile.height))
        if not part.getbbox():
            raise ValueError('blank generated tile '+name)
        x=l+a
        if i:
            prev=result.crop((x,t,x+width,t+overlap))
            cur=part.crop((0,0,width,overlap))
            diff=np.asarray(ImageChops.difference(prev,cur))
            if diff.mean()>18 or (diff.max(2)>65).mean()>.06:
                raise ValueError('inconsistent overlap at '+name+'; regenerate this pair')
            ramp=np.linspace(0,1,overlap,dtype=np.float32)
            alpha=Image.fromarray(np.rint(255*ramp*ramp*(3-2*ramp)).astype('uint8')[:,None]).resize((width,overlap))
            part.paste(Image.composite(cur,prev,alpha),(0,0))
        result.paste(part,(x,t))
    result=rotate(result,v)
    x,y=meta['paste_x'],meta['paste_y']
    w,h=meta['original']
    original=canvas.crop((x,y,x+w,y+h))
    validate(meta,original,result,meta['format'],FORMATS)
    if digest(result.crop((x,y,x+w,y+h)))!=meta['sha256']:
        raise ValueError('protected pixels changed')
    require_seams(result,y if v else x,h if v else w,v)
    with staged([dest],False) as path:
        result.save(path,format='PNG',icc_profile=SRGB_BYTES)
    return len(plan)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['split','join'])
    parser.add_argument('canvas',type=Path)
    parser.add_argument('--meta',required=True,type=Path)
    parser.add_argument('--folder',required=True,type=Path)
    parser.add_argument('--size',type=int,default=1536)
    parser.add_argument('--overlap',type=int,default=96)
    parser.add_argument('-o',type=Path)
    a=parser.parse_args()
    if (a.mode=='join')!=bool(a.o):
        parser.error('only join requires -o')
    try:
        meta=read(a.meta)
        with narrow_bands(True),Image.open(a.canvas) as canvas:
            budget(canvas.size)
            if canvas.format!='PNG' or canvas.mode!='RGB':
                raise ValueError('expected RGB canvas PNG')
            n=join(canvas,meta,a.folder,a.o) if a.o else split(canvas,meta,a.folder,a.size,a.overlap)
            print('tiles',n,'next: merge' if a.o else 'supply NAME_generated.png for each tile')
    except (OSError,ValueError,KeyError,TypeError,Image.DecompressionBombError) as exc:
        parser.error(str(exc))


if __name__=='__main__':
    main()
