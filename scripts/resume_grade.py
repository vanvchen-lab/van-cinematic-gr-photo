"""Replay a verified expansion job. No paths or commands are executed from metadata."""
import argparse
import hashlib
from PIL.PngImagePlugin import PngInfo
import subprocess
import sys
import tempfile
from pathlib import Path
from PIL import Image
from photo_input import open_photo
from colour_io import working_rgb, check_alignment_metadata
from expansion import read, chain
from photo_config import FORMATS
from workflow import MASKS
import subject_colour


def restore(args, temp, parser):
    meta=read(args.meta)
    if meta.get("remaining"):
        raise ValueError("finish all expansion steps before grading")
    t=meta.get("task")
    if not isinstance(t,dict) or t.get("requested_mode") not in ("preview","frame"):
        raise ValueError("requires an automatic expansion task")
    with open_photo(args.image) as raw:
        canvas=working_rgb(raw,parser)
    x=y=0
    for child,original,left,top in chain(canvas,meta,FORMATS):
        x+=left
        y+=top
    if t.get("narrow_bands") and not args.narrow_bands:
        raise ValueError("repeat --narrow-bands to resume this task")
    argv=[str(args.image),"-o",str(args.output),"--seam-meta",str(args.meta)]
    if args.recipe:
        t=dict(t,recipe=args.recipe,auto_strength=False)
    for key in ("recipe","format","presentation","strength","grain","vignette","width",
                "bar_scale","hdf","drc","clarity","subject_style"):
        if key in ("strength","grain") and t.get("auto_strength"):
            continue
        if key=="subject_style" and t.get("recipe") not in ("auto","selective"):
            continue
        if t.get(key) is not None:
            argv.append("--"+key.replace("_","-")+"="+str(t[key]))
    if t.get("deliver_rotate") is False:
        argv.append("--no-deliver-rotate")
    # Older tasks without this flag used the ordinary rendering path.
    argv.append("--rich" if t.get("rich") is True else "--no-rich")
    for key in ("finish","auto_strength","legacy","original_gamut","narrow_bands"):
        if t.get(key) is True:
            argv.append("--"+key.replace("_","-"))
    if meta.get("screen_size"):
        argv.append("--screen-size="+"x".join(map(str,meta["screen_size"])))
    extended = getattr(args,"extended_depth",None)
    if extended and (not t.get("depth_map") or t["depth_map"]=="auto" or
                     extended.resolve()==args.output.resolve()):
        raise ValueError("extended depth needs an original manual map and separate output")
    supplied={}
    for key in (*MASKS,"preferences"):
        source=getattr(args,key)
        if not t.get(key):
            if source:
                raise ValueError("unexpected input "+key)
            continue
        if t[key]=="auto" and key in ("subject_mask","depth_map"):
            if source is not None and str(source)!="auto":
                raise ValueError("cannot replace automatic "+key+" during recovery")
            supplied[key]="auto"
            continue
        if not source or not source.is_file():
            raise ValueError("provide original --"+key.replace("_","-"))
        with source.open("rb") as stream:
            if hashlib.file_digest(stream,"sha256").hexdigest()!=t["assets"][key]:
                raise ValueError("changed asset "+key)
        if source.resolve()==args.output.resolve():
            raise ValueError("output conflicts with input asset")
        supplied[key]=source
    if t.get("choice_log"):
        argv.append("--choice-log")
    if "preferences" in supplied:
        argv.extend(["--preferences",str(supplied["preferences"])])
    for key in ("subject_mask","focus_mask","depth_map"):
        if key=="subject_mask" and t.get("recipe") not in ("selective","auto"):
            continue
        if key not in supplied:
            continue
        source=supplied[key]
        flag="--"+key.replace("_","-")
        if key=="depth_map" and source=="auto":
            argv.extend([flag,"auto"])
            continue
        if key=="subject_mask":
            mask=subject_colour.load_mask(original,source)
            review = bool(mask.info.get("review"))
            if t.get("gray_point") or t.get("colour_point"):
                mask=subject_colour.refine(original,mask,t["gray_point"],t["colour_point"])
            if "subject_trimap" in supplied:
                mask=subject_colour.constrain(mask,supplied["subject_trimap"])
        else:
            with Image.open(source) as raw:
                if raw.mode!="L" or raw.format!="PNG" or raw.size!=original.size:
                    raise ValueError("invalid original "+key)
                check_alignment_metadata(raw)
                mask=raw.copy()
        info = PngInfo()
        if key=="depth_map":
            if not extended or not args.confirm_depth:
                raise ValueError("supply --extended-depth and --confirm-depth after checking perspective")
            with Image.open(extended) as raw:
                check_alignment_metadata(raw)
                if raw.format!="PNG" or raw.mode!="L" or raw.size!=canvas.size:
                    raise ValueError("expected full canvas L PNG depth")
                full=raw.copy()
            if full.crop((x,y,x+mask.width,y+mask.height)).tobytes()!=mask.tobytes():
                raise ValueError("changed original depth")
        else:
            full=Image.new("L",canvas.size)
            full.paste(mask,(x,y))
            if key=="subject_mask":
                info.add_text("van_mask_source","auto_recomputed" if source=="auto" else "manual")
                if review or mask.info.get("review"):
                    info.add_text("review","1")
        dest=temp/(key+".png")
        full.save(dest,pnginfo=info)
        argv.extend([flag,str(dest)])
    return argv


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("image",type=Path)
    parser.add_argument("--meta",type=Path,required=True)
    parser.add_argument("-o","--output",type=Path,required=True)
    parser.add_argument("--recipe",help="override the recommended recipe after user selection")
    for key in (*MASKS,"preferences"):
        parser.add_argument("--"+key.replace("_","-"),type=Path)
    parser.add_argument("--extended-depth",type=Path)
    parser.add_argument("--confirm-depth",action="store_true")
    parser.add_argument("--narrow-bands",action="store_true")
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        try:
            from safeguards import narrow_bands
            with narrow_bands(args.narrow_bands):
                argv=restore(args,Path(folder),parser)
            if args.narrow_bands and "--narrow-bands" not in argv:
                argv.append("--narrow-bands")
        except (KeyError,TypeError,ValueError,OSError,Image.DecompressionBombError) as exc:
            parser.error(str(exc))
        return subprocess.run([sys.executable,"-B",str(Path(__file__).with_name("cinematic_frame.py")),*argv]).returncode


if __name__=="__main__":
    raise SystemExit(main())
