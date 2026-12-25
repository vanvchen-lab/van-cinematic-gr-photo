"""Mask-dependent selective colour. Never used for static LUT sampling."""
import hashlib
from functools import lru_cache
from dataclasses import dataclass
import sys
import numpy as np
from rgb_math import rgb_max, rgb_min, rgb_span
from PIL import Image
from colour_io import check_alignment_metadata

from photo_config import MODELS
from safeguards import BAND_ROWS
MODEL, _, SHA = next(row for row in MODELS["download"] if row[0].startswith("selfie_"))


def validate_mask(mask, size):
    if mask is None or mask.mode != "L" or mask.size != size:
        raise ValueError("selective requires an aligned grayscale --subject-mask")
    if mask.getextrema() != (0,255):
        raise ValueError("subject mask needs both black background and white foreground")
    return mask


@lru_cache(maxsize=4)
def _verified(path, identity):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest() == SHA


def valid_model(path):
    try:
        st = path.stat()
        return path.is_file() and _verified(path,(st.st_dev,st.st_ino,st.st_size,st.st_ctime_ns,st.st_mtime_ns))
    except OSError:
        return False


@dataclass(frozen=True)
class SilhouetteBounds:
    """Only the exact framing lock, never a colour/optics matte."""
    box: tuple | None
    review: bool


def _union(a,b):
    if a is None:
        return b
    if b is None:
        return a
    return min(a[0],b[0]),min(a[1],b[1]),max(a[2],b[2]),max(a[3],b[3])


def _mask_bounds(mask):
    validate_mask(mask,mask.size)
    return SilhouetteBounds(mask.point(lambda x:255 if x>=96 else 0).getbbox(),
                            bool(mask.info.get("review")))


def _refine_tile(im,mask,core,guide,radius):
    # Original guided filter and halo. Endpoint alpha pixels are invariant
    # (4*a*(1-a)==0), so even a halo touching an edge cannot affect them.
    tile=mask.crop(core)
    if sum(tile.histogram()[1:255])==0:
        return tile
    x,y,u,v=core
    box=(max(0,x-3*radius),max(0,y-3*radius),
         min(im.width,u+3*radius),min(im.height,v+3*radius))
    a=np.asarray(mask.crop(box),np.float32)/255
    if a.min()==a.max():
        return tile
    edge=4*a*(1-a)
    detail=guide(np.asarray(im.crop(box)),a,radius,55.)
    output=Image.fromarray(np.rint(255*np.clip(a+.8*edge*(detail-a),0,1)).astype('uint8'))
    return output.crop((x-box[0],y-box[1],u-box[0],v-box[1]))


def _native_refine(im,mask,guide,*,bounds_only=False):
    radius=min(12,max(2,round(max(im.size)/600)))
    # A studio lock needs only the threshold-96 outer rectangle. Because
    # zero remains zero and opaque remains opaque, fully opaque pixels give
    # guaranteed inside bounds; every possible extension must come from a
    # nonzero source alpha. Refine only tiles potentially extending those
    # bounds; interior fractional edges remain relevant to full matte use.
    fast=bounds_only and mask.getextrema()==(0,255)
    if fast:
        bounds=mask.point(lambda x:255 if x==255 else 0).getbbox()
        refined=None
    else:
        bounds=None
        refined=mask.copy()
    for y in range(0,im.height,512):
        for x in range(0,im.width,768):
            core=(x,y,min(x+768,im.width),min(y+512,im.height))
            if fast:
                possible=mask.crop(core).getbbox()
                if possible is None:
                    continue
                possible=tuple(q+(x if i%2==0 else y) for i,q in enumerate(possible))
                if (bounds[0]<=possible[0] and bounds[1]<=possible[1] and
                        bounds[2]>=possible[2] and bounds[3]>=possible[3]):
                    continue
            tile=_refine_tile(im,mask,core,guide,radius)
            if fast:
                box=tile.point(lambda v:255 if v>=96 else 0).getbbox()
                if box:
                    box=tuple(q+(x if i%2==0 else y) for i,q in enumerate(box))
                    bounds=_union(bounds,box)
            else:
                refined.paste(tile,(x,y))
    if fast:
        return SilhouetteBounds(bounds,bool(mask.info.get("review")))
    return _mask_bounds(refined) if bounds_only else refined


def person_mask(im, *, probe=False, corroborate=None, bounds_only=False):
    """Infer once before framing. Cap confidence-map memory for large originals."""
    import vision
    path = vision.models()/MODEL
    if not valid_model(path):
        raise ValueError("missing or invalid segmentation model, run setup or supply --subject-mask PNG")
    try:
        vision.native()
    except OSError:
        pass  # MediaPipe may bundle native libraries on this platform.
    from detector_runtime import mediapipe as load_mediapipe
    mp = load_mediapipe()
    api = mp.tasks.vision
    thumb = im.copy()
    thumb.thumbnail((1024,1024))
    data = np.ascontiguousarray(thumb)
    options = api.ImageSegmenterOptions(base_options=mp.tasks.BaseOptions(model_asset_buffer=path.read_bytes()),
                                         output_confidence_masks=True)
    with api.ImageSegmenter.create_from_options(options) as engine:
        if list(engine.labels)[:5] != ["background","hair","body-skin","face-skin","clothes"]:
            raise ValueError("unexpected segmentation model labels")
        result = engine.segment(mp.Image(image_format=mp.ImageFormat.SRGB,data=data))
        planes = [m.numpy_view().reshape(data.shape[:2]) for m in result.confidence_masks]
        if probe:
            if len(planes)<5 or not all(np.isfinite(m).all() for m in planes):
                raise ValueError("invalid segmentation output")
            return True
        if corroborate is not None:
            # Only a scalar vote leaves the segmenter. No per-pixel mask
            # from this check may influence colour, grain or framing.
            l,t,r,b = (round(np.clip(c,0.,1.)*thumb.size[i%2])
                       for i,c in enumerate(corroborate))
            if r-l < 12 or b-t < 12:
                return False
            hair,skin,head,cloth = (m[t:b,l:r]>.70 for m in planes[1:5])
            anatomy = (hair & ~cloth) | skin | head
            return bool(cloth.mean()>.085 and anatomy.mean()>.016
                        and (skin | head).mean()>.004
                        and (cloth | anatomy).mean()>.18)
        labels=list(engine.labels)
        accessory=planes[labels.index("others")].copy() if "others" in labels else None
        prob = 1-planes[0]
        evidence = np.maximum.reduce(planes[1:5])
        area = (prob>.5).mean()
        # A car interior or plush toy may score as clothes with no head or limbs.
        head = np.maximum(planes[1],planes[3])
        anatomy = (head>.70).mean() >= .002 or (planes[2]>.70).mean() >= .01
        # Hair alone can be a distant runway or a reflection on a window.
        corroborated = (np.maximum.reduce(planes[2:5])>.70).mean() >= .001
        dark_cabin = area > .60 and data[prob>.5].mean() < 26
        if not (anatomy and corroborated and not dark_cabin and .008 <= area <= .90
                and (evidence>.8).mean() >= .003):
            raise ValueError("uncertain person, supply a reviewed --subject-mask PNG")
    # Keep fractional edges. Filter at native guide resolution when available.
    try:
        from native_runtime import opencv
        cv2 = opencv()
        prob = cv2.ximgproc.guidedFilter(data,prob,4,65.)
    except (ImportError, AttributeError):
        pass
    w = np.clip((prob-.27)/.46,0,1)
    w = w*w*(3-2*w)
    print(f"subject_coverage={area:.2%} verify hair, hands and accessories",file=sys.stderr)
    mask=Image.fromarray(np.rint(w*255).astype('uint8'))
    import portrait_matte
    path=vision.models()/portrait_matte.MODEL
    if path.is_file():
        detail=portrait_matte.infer(thumb,path)
        base=mask
        mask=portrait_matte.consensus(base,detail)
        if accessory is not None and mask is not base:
            mask=portrait_matte.accessories(base,mask,accessory,data)
    mask=mask.resize(im.size,Image.Resampling.BILINEAR)
    if im.size==thumb.size:
        return _mask_bounds(mask) if bounds_only else mask
    try:
        from cv2.ximgproc import guidedFilter
    except (ImportError,AttributeError):
        return _mask_bounds(mask) if bounds_only else mask
    return _native_refine(im,mask,guidedFilter,bounds_only=bounds_only)


def load_mask(im, spec, *, bounds_only=False):
    if str(spec)=="auto":
        try:
            mask = person_mask(im,bounds_only=True) if bounds_only else person_mask(im)
        except (ImportError,OSError,RuntimeError) as exc:
            raise ValueError("person segmentation unavailable, supply --subject-mask PNG") from exc
    else:
        with Image.open(spec) as src:
            if src.format!="PNG" or src.mode!="L" or src.size!=im.size:
                raise ValueError("subject mask must be an aligned 8-bit L PNG before crop")
            check_alignment_metadata(src)
            mask=src.copy()
    if bounds_only:
        if isinstance(mask,SilhouetteBounds):
            return mask
        return _mask_bounds(validate_mask(mask,im.size))
    return validate_mask(mask,im.size)


def paper(im,mask):
    """Select a common monochrome response from background colour variation."""
    sample = im.copy()
    sample.thumbnail((192,192))
    rgb = np.asarray(sample,np.float32)/255
    alpha = np.asarray(mask.resize(sample.size,Image.Resampling.BOX))
    bg = rgb[alpha<24]
    base = np.array([.27,.63,.10],np.float32)
    if len(bg)<64:
        return base,0.
    # Preserve ordering of neutral ramps. Prefer separation of different
    # materials at similar brightness without turning blue skies black.
    choices = np.array([base,[.39,.54,.07],[.20,.69,.11],[.25,.55,.20]],np.float32)
    tones = bg @ choices.T
    merit = tones.std(0)-.35*np.abs(tones-tones[:,:1]).mean(0)
    mix = .35*base + .65*choices[merit.argmax()]
    spread = np.percentile(bg @ mix,[10,90])
    curve = float(np.clip((.62-np.ptp(spread))*.4,-.06,.16))
    return mix,curve


# Black floor, paper white, mid contrast, exposure lift, chroma multiplier.
STYLES = {
    "natural": (.020, .982, .055, .010, 1.),
    "cinema": (.027, .959, .25, -.008, .83),
    "editorial": (.015, .994, .08, .044, .94),
    "street": (.008, .988, .44, -.015, .74),
    "original": None,
    "auto": None,
}


def review_auto(im, mask, faces, style="natural"):
    """Veto inferred masks that miss faces or concentrate colour in fuzzy edges."""
    thumb = im.copy()
    thumb.thumbnail((384,384))
    m = mask.resize(thumb.size,Image.Resampling.BOX)
    if m.getextrema() != (0,255):
        return "uncertain"
    alpha = np.asarray(m)
    for face in faces:
        l,t,r,b = [max(0, round(v*thumb.size[i%2]/im.size[i%2])) for i,v in enumerate(face)]
        if (r-l)*(b-t) < .002*thumb.width*thumb.height:
            x,y,right,bottom = (max(0,round(v)) for v in face)
            dx,dy = (right-x)//5,(bottom-y)//5
            if right<=x or bottom<=y:
                return "small_face_unassessed"
            native = np.asarray(mask.crop((x+dx,y+dy,right-dx,bottom-dy)))
            if (native>160).mean() < .75:
                return "small_face_coverage"
            continue
        dx,dy = (r-l)//5,(b-t)//5
        inner = alpha[t+dy:b-dy,l+dx:r-dx]
        if inner.size and (inner>160).mean() < .75:
            return "face_coverage"
    out = np.asarray(render(thumb,m,style=style))
    chroma = rgb_span(out).astype(float)
    if chroma[alpha>=248].mean() < 16:
        return "weak_colour"
    if chroma[alpha<225].sum() > .12*chroma.sum():
        return "edge_spill"
    return "ok"


def choose_style(im,mask):
    small=im.resize((128,128))
    a=np.asarray(mask.resize(small.size))
    y=np.asarray(small.convert("L"))
    fg=y[a>=200]
    if fg.size and fg.mean()<82:
        return "editorial"
    if rgb_span(np.asarray(small)).mean()>56:
        return "cinema"
    if y.std()<32:
        return "street"
    return "natural"


def render(im, mask, *, original=False, style="natural"):
    if style=="auto":
        style=choose_style(im,mask)
        print("subject_style="+style,file=sys.stderr)
    validate_mask(mask,im.size)
    if original or style=="original":
        return Image.composite(im,im.convert("L").convert("RGB"),mask)
    # One continuous luminance field across the silhouette. Only chroma
    # depends on alpha, so a translucent hair never changes the tone curve.
    floor, white, contrast, lift, density = STYLES[style]
    mix,curve = paper(im,mask)
    small=np.asarray(im.resize((96,96)),np.float32)/255
    zones=np.asarray(mask.resize((96,96)))
    background=small[zones<24]
    reflected=np.zeros(3,np.float32)
    if len(background)>128:
        average=background.mean(0)
        reflected=average-average.mean()
    out = Image.new("RGB",im.size)
    band=min(256,BAND_ROWS.get())
    for y in range(0,im.height,band):
        box = (0,y,im.width,min(y+band,im.height))
        rgb = np.asarray(im.crop(box),np.float32)/255
        alpha = np.asarray(mask.crop(box),np.float32)/255
        gray = rgb @ mix
        mid = gray*(1-gray)
        local_lift = lift
        if style=="editorial":
            local_lift -= .014*np.clip((gray-.68)/.22,0,1)
        tone = floor + (white-floor)*gray + ((contrast+curve)*(gray-.5)+4*local_lift)*mid
        span = rgb_span(rgb)
        # A soft shoulder for bright costumes. Keep muted warm tones alive,
        # tapering their saturation in deep shadows and specular reflections.
        r,g,b = rgb.transpose(2,0,1)
        warmth = np.clip((r-g)*14,0,1)*np.clip((g-b)*18,0,1)
        warm_mid = warmth*np.clip((.53-span)*4,0,1)*4*mid
        gain = density*(.965 - .39*np.clip((span-.12)/.55,0,1))
        gain += warm_mid*(.055+.2*(1-density))
        gain *= .78+.22*np.clip(mid*9,0,1)
        # Pink-red midtones can be muted twice by density and by the shadow
        # taper. Recover some original colour inside the matte only. Vivid
        # clothing and translucent edges retain the stronger compression.
        rose=np.clip((r-np.maximum(g,b))/.15,0,1)*np.clip((.16-np.abs(g-b))/.10,0,1)
        rose*=np.clip((.50-span)/.16,0,1)*np.clip(mid*6,0,1)*alpha**2
        gain += .62*rose*np.maximum(0,.94-gain)
        # The natural and editorial defaults used to lose 7--15% of
        # moderate interior colour even with confident, fully opaque
        # masks. Restore a little source dye only in the true foreground;
        # hair, uncertain matte edges and near-neutral/high-chroma
        # materials are outside this continuously feathered allowance.
        def soft(x):
            x=np.clip(x,0,1)
            return x*x*(3-2*x)
        style_amount={"natural":.13,"editorial":.105,"cinema":.070,"street":.045}[style]
        reserve=(soft((alpha-.86)/.14)*soft((span-.07)/.12)*soft((.48-span)/.20)
                 *soft((gray-.13)/.21)*soft((.90-gray)/.18)
                 *soft((rgb_min(rgb)-.025)/.092)*soft((.965-rgb_max(rgb))/.115))
        gain += style_amount*reserve*np.maximum(0.,(.99-gain)/.20).clip(0,1)
        tone += .012*warm_mid*alpha*(1-gray)
        # Reduce colour spill on uncertain edges, keep the background neutral.
        gain *= alpha*(.62+.38*alpha)
        # Suppress reflected background colour selectively in shadows and
        # translucent edges. No additive tint on neutral or masked pixels.
        chroma=rgb-gray[...,None]
        spill=np.clip((chroma@reflected)*6,0,1)
        gain *= 1-.30*spill*np.maximum(1-alpha,(1-gray)**2)*(1-.7*warm_mid)
        room=np.minimum(tone/np.maximum(.001,-rgb_min(chroma)),
                        (1-tone)/np.maximum(.001,rgb_max(chroma)))
        result = tone[...,None]+chroma*np.minimum(room,gain)[...,None]
        out.paste(Image.fromarray(np.rint(np.clip(result,0,1)*255).astype("uint8")),(0,y))
    return out


def colour_contrast(im, mask):
    """Prefer colour isolation for a distinct, chromatic subject on quiet scenery."""
    data = np.asarray(im.resize((180,180),Image.Resampling.BOX))
    alpha = np.asarray(mask.resize((180,180),Image.Resampling.BOX))
    inside, outside = alpha>=248, alpha<=7
    if not (.085 <= inside.mean() <= .60 and outside.mean()>=.28):
        return False
    if (1-inside.mean()-outside.mean())>.085:
        return False
    span = rgb_span(data)
    fg,bg = span[inside],span[outside]
    return (fg.mean()>=26 and fg.mean()>1.32*bg.mean() and bg.mean()<29
            and (fg>42).mean()>.14 and (bg>65).mean()<.10)


def constrain(mask,path):
    """Apply reviewed foreground/background strokes before any crop or resize."""
    with Image.open(path) as source:
        if source.format!="PNG" or source.mode!="L" or source.size!=mask.size:
            raise ValueError("subject trimap requires aligned L PNG")
        check_alignment_metadata(source)
        if any(n for i,n in enumerate(source.histogram()) if i not in (0,128,255)):
            raise ValueError("subject trimap accepts only 0, 128 and 255")
        keep=source.point(lambda x:255 if x==128 else 0)
        return validate_mask(Image.composite(mask,source,keep),mask.size)


def refine(im,mask,gray,colour):
    """Bounded, edge-aware strokes in corrected source coordinates."""
    try:
        from native_runtime import opencv
        cv2 = opencv()
    except ImportError as exc:
        raise ValueError("mask points require OpenCV") from exc
    result=mask.copy()
    for target,points in ((0,gray),(255,colour)):
        for x,y,r in points:
            if not (0<=x<im.width and 0<=y<im.height and 0<r<=1024):
                raise ValueError("mask point outside corrected image or radius outside 1..1024")
            l,t=max(0,x-r),max(0,y-r)
            box=l,t,min(im.width,x+r+1),min(im.height,y+r+1)
            lab=cv2.cvtColor(np.asarray(im.crop(box)),cv2.COLOR_RGB2Lab)
            h,w=lab.shape[:2]
            yy,xx=np.ogrid[:h,:w]
            d2=(yy+t-y)**2+(xx+l-x)**2
            barrier=np.zeros((h+2,w+2),np.uint8)
            barrier[1:-1,1:-1]=(d2>r*r)
            # Edge transitions and a fixed distance to the original seed
            # both matter. A slow gradient must not spread across a face.
            tol=(36,12,12)
            cv2.floodFill(lab,barrier,(x-l,y-t),0,tol,tol,
                          4|cv2.FLOODFILL_MASK_ONLY|cv2.FLOODFILL_FIXED_RANGE|(2<<8))
            hit=barrier[1:-1,1:-1]==2
            weights=np.minimum(1.,(r-np.sqrt(d2)+1)/max(1.,r*.1))
            alpha=Image.fromarray(np.rint(np.where(hit,255*weights,0)).astype('uint8'))
            result.paste(target,box,alpha)
    return validate_mask(result,im.size)
