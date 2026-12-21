"""Mask-dependent selective colour. Never used for static LUT sampling."""
import hashlib
import sys
import numpy as np
from PIL import Image

MODEL = "selfie_multiclass_256x256.tflite"
SHA = "c6748b1253a99067ef71f7e26ca71096cd449baefa8f101900ea23016507e0e0"


def validate_mask(mask, size):
    if mask is None or mask.mode != "L" or mask.size != size:
        raise ValueError("selective requires an aligned grayscale --subject-mask")
    if mask.getextrema() != (0,255):
        raise ValueError("subject mask needs both black background and white foreground")
    return mask


def person_mask(im):
    """Infer once before framing. Cap confidence-map memory for large originals."""
    import vision
    path = vision.models()/MODEL
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != SHA:
        raise ValueError("missing or invalid segmentation model, run setup or supply --subject-mask PNG")
    vision.native()
    import mediapipe as mp
    api = mp.tasks.vision
    thumb = im.copy()
    thumb.thumbnail((1024,1024))
    data = np.ascontiguousarray(thumb)
    options = api.ImageSegmenterOptions(base_options=mp.tasks.BaseOptions(model_asset_path=str(path)),
                                         output_confidence_masks=True)
    with api.ImageSegmenter.create_from_options(options) as engine:
        if list(engine.labels)[:5] != ["background","hair","body-skin","face-skin","clothes"]:
            raise ValueError("unexpected segmentation model labels")
        result = engine.segment(mp.Image(image_format=mp.ImageFormat.SRGB,data=data))
        planes = [m.numpy_view().reshape(data.shape[:2]) for m in result.confidence_masks]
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
        import cv2
        prob = cv2.ximgproc.guidedFilter(data,prob,4,65.)
    except (ImportError, AttributeError):
        pass
    w = np.clip((prob-.27)/.46,0,1)
    w = w*w*(3-2*w)
    print(f"subject_coverage={area:.2%} verify hair, hands and accessories",file=sys.stderr)
    return Image.fromarray(np.rint(w*255).astype('uint8')).resize(im.size,Image.Resampling.BILINEAR)


def load_mask(im, spec):
    if str(spec)=="auto":
        try:
            mask = person_mask(im)
        except (ImportError,OSError,RuntimeError) as exc:
            raise ValueError("person segmentation unavailable, supply --subject-mask PNG") from exc
    else:
        with Image.open(spec) as src:
            if src.format!="PNG" or src.mode!="L" or src.size!=im.size:
                raise ValueError("subject mask must be an aligned 8-bit L PNG before crop")
            mask=src.copy()
    return validate_mask(mask,im.size)


def render(im, mask, *, original=False):
    validate_mask(mask,im.size)
    if original:
        return Image.composite(im,im.convert("L").convert("RGB"),mask)
    # One continuous luminance field across the silhouette. Only chroma
    # depends on alpha, so a translucent hair never changes the tone curve.
    out = Image.new("RGB",im.size)
    for y in range(0,im.height,256):
        box = (0,y,im.width,min(y+256,im.height))
        rgb = np.asarray(im.crop(box),np.float32)/255
        alpha = np.asarray(mask.crop(box),np.float32)/255
        gray = rgb @ np.array([.27,.63,.10],np.float32)
        tone = .023 + .956*gray + .038*(gray-.5)*gray*(1-gray)
        span = np.ptp(rgb,axis=2)
        gain = .89 - .30*np.clip((span-.16)/.55,0,1)
        # Reduce colour spill on uncertain edges, keep the background neutral.
        gain *= alpha*(.62+.38*alpha)
        result = tone[...,None]+(rgb-gray[...,None])*gain[...,None]
        out.paste(Image.fromarray(np.rint(result*255).astype("uint8")),(0,y))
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
    span = np.ptp(data,axis=2)
    fg,bg = span[inside],span[outside]
    return (fg.mean()>=26 and fg.mean()>1.32*bg.mean() and bg.mean()<29
            and (fg>42).mean()>.14 and (bg>65).mean()<.10)
