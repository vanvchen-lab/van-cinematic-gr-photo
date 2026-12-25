"""Bound newly introduced colour, with separate spatial protection for faces.

All transforms operate in display-referred sRGB. A channel range is a proxy
for colour separation, not a perceptual colour difference.
"""
import numpy as np
from rgb_math import rgb_max, rgb_min, rgb_span
from PIL import Image
from photo_config import QUALITY

def smooth(x):
    x = np.clip(x,0,1)
    return x*x*(3-2*x)

# Soft limits in 8-bit channel steps. General, sky, foliage and warm dye
# allowances refer to added colour, not the total chroma of the source.
# The last two columns govern face chroma change and face luminance change.
BALANCE = {
    #                   general blue leaf warm face light
    "positive":          (60, 55, 53, 65, 11, 14),
    "negative":          (42, 34, 37, 35, 10, 12),
    "bleach":            (33, 31, 29, 31, 10, 15),
    "golden":            (54, 39, 42, 66, 12, 14),
    "bluehour":          (43, 47, 33, 40, 10, 13),
    "neon":              (57, 51, 43, 62, 12, 15),
    "portrait":          (36, 33, 33, 28,  8, 10),
    "alpine":            (48, 43, 45, 43,  9, 12),
    "window":            (39, 35, 33, 43, 10, 14),
    "cross":             (55, 43, 49, 47, 12, 15),
    "retro":             (41, 34, 33, 40, 11, 13),
    "flash":             (42, 38, 32, 39,  9, 12),
    "vivid":             (57, 48, 50, 59, 11, 13),
    "hdrtone":           (38, 33, 32, 35,  9, 12),
    "cinema_yellow":     (46, 32, 38, 52, 11, 14),
    "cinema_green":      (43, 37, 42, 35, 11, 14),
    "gr_snap":           (58, 48, 49, 79, 11, 15),
    "gr_mist":           (27, 22, 27, 27,  9, 12),
    "gr_night":          (64, 64, 41, 56, 11, 15),
    "sony_fl":           (53, 52, 54, 42, 10, 13),
    "sony_in":           (34, 34, 28, 30,  9, 12),
    "sony_sh":           (37, 40, 34, 30,  8, 15),
    "sony_vv2":          (59, 49, 57, 56, 11, 12),
    "canon_portrait":    (43, 39, 39, 31,  8, 12),
    "canon_detail":      (45, 40, 44, 40,  9, 12),
    "canon_land":        (56, 49, 60, 49, 10, 12),
    "fuji_chrome":       (40, 35, 32, 38, 10, 14),
    "fuji_velvia":       (62, 60, 54, 70, 11, 14),
    "fuji_eterna":       (32, 30, 25, 27,  9, 12),
    "fuji_reala":        (46, 36, 48, 45,  9, 12),
    "print400":          (44, 37, 40, 44, 10, 13),
    # Film Grit keeps a visible split and coarse grain while keeping the
    # face budget close to the safer print recipes.
    # The reference stock keeps faces in their recorded colour locus even
    # under cyan shade and practical amber. Use a tighter face-chroma budget
    # than the environmental split so the background can carry the look while
    # skin, lips and facial texture remain recognisable.
    "film_grit":         (46, 38, 41, 46, 8, 13),
}

# Keep high contrast monochrome punch away from the face without introducing
# colour. Standard has no entry because it must remain an identity transform.
MONO_LIGHT = {"mono": 16, "hardmono": 23, "softmono": 13, "hicontrast": 27}


def luminance(rgb):
    # Evaluate the three terms in a fixed order across strips and LUT layouts.
    return .213*rgb[...,0] + .715*rgb[...,1] + .072*rgb[...,2]


def base_density(key, source_span, chroma):
    """Leave room for print colour before adding R+ and mapping the gamut."""
    limit = BALANCE[key][0] / 255
    span = rgb_span(chroma)
    added = np.maximum(span - source_span - .33*limit, 0)
    over = added*added/(added + .45*limit)
    return chroma*(1-over/np.maximum(.001,span))[...,None]


def limit_palette(key, source, luma, graded, *, material_room=None):
    """Roll off excessive buildup after the stacked R+ colour stages."""
    base, sky, leaf, warm, _, _ = BALANCE[key]
    r, g, b = source.transpose(2, 0, 1)
    blue = smooth((b-r)/.20)*smooth((b-g+.02)/.13)
    green = smooth((g-r+.02)/.16)*smooth((g-b)/.15)
    red = smooth((r-np.maximum(g,b))/.20)
    limit = base + (sky-base)*blue + (leaf-base)*green + (warm-base)*red
    if material_room is not None:
        limit=limit*(1.+material_room)
    span = rgb_span(source)
    # Blue in shade and already vivid paint reach excessive density first.
    limit *= (.47 + .53*smooth((luma-.10)/.32))*(1-.45*smooth((span-.40)/.39))
    # Stay gentle in the pink-red range even when no detector is available.
    rose = red*smooth((.14-np.abs(g-b))/.10)*smooth((.56-span)/.24)
    limit *= (1-.22*rose)/255
    added = rgb_span(graded)-span
    change = graded-source
    # Also constrain strong hue swings of muted surfaces. Faded and
    # cross-processed colours should still be free to lose saturation.
    swing = rgb_span(change)
    # A blue-to-violet turn can be conspicuous even at fixed channel range.
    # Slow that turn where the source is bluish and the green channel falls.
    violet=smooth((b-g)/.14)*smooth((b-r+.025)/.12)
    bend=np.maximum(0,change[:,:,2]-change[:,:,1])
    demand = np.maximum(added, .45*swing*np.minimum(1,span/.10))
    demand = np.maximum(demand,1.36*violet*bend)
    over = np.maximum(demand-.50*limit, 0)
    fraction = over*over/np.maximum(1e-7,(.50*limit+over)*demand)
    # Do not change the neutral/black/primary endpoints shared with plain LUTs.
    field = smooth((span-.04)/.065)*smooth((.96-span)/.18)
    field *= smooth((luma-.14)/.072)*smooth((.90-luma)/.08)
    fraction *= field
    # Interpolate toward source chromaticity at the developed brightness.
    # One common offset avoids hard clamping single colour channels.
    carry = np.clip(luminance(change), -.9*rgb_min(source), .9*(1-rgb_max(source)))
    graded = graded + fraction[...,None]*(carry[...,None]-change)
    # In a blue sky the position of green between the two outer channels
    # defines the hue. Compress excessive turns towards magenta even if the
    # channel range is unchanged. Keep luma and the blue-red split fixed.
    u,v,w=graded.transpose(2,0,1)
    sky=field*smooth((b-g)/.055)*smooth((g-r)/.060)*smooth((b-r)/.17)
    angle=np.clip((g-r)/np.maximum(.001,b-r),0,1)
    extent=np.maximum(.01,w-u)
    excess=np.maximum(0,angle*extent-(v-u)-.045*extent)
    correction=sky*(excess*excess/(excess+.055*extent))
    headroom=np.minimum(np.minimum(u,w)/.715,(1-v)/.285)
    correction=np.minimum(correction,.98*np.maximum(0,headroom))
    graded = graded + correction[...,None]*np.array([-.715,.285,-.715],np.float32)
    graded=preserve_foliage(source,luma,span,graded)
    graded=preserve_aqua(source,luma,span,graded)
    if key in ("gr_snap", "positive", "vivid", "gr_night", "sony_fl", "sony_vv2",
               "canon_land", "fuji_velvia", "fuji_reala", "portrait",
               "window", "canon_portrait", "alpine"):
        graded = blue_density(source, luma, span, graded)
    if key == "alpine":
        return graded
    if key != "film_grit":
        graded = leaf_density(key, source, luma, span, graded)
    if key in ("gr_snap", "gr_night", "vivid", "film_grit", "sony_fl"):
        # A pale olive surface can still pick up green at the soft edges
        # of the leaf model. Remove only the new lead over both neighbours.
        # Equal red and blue compensation preserves their separation.
        u,v,w = graded.transpose(2,0,1)
        field = smooth((g-r+.012)/.026)*smooth((g-b-.012)/.045)
        field *= smooth((luma-.09)/.10)*smooth((.96-luma)/.12)*smooth((.88-span)/.22)
        excess = np.maximum(0., v-np.maximum(u,w)-np.maximum(0.,g-np.maximum(r,b))-.003)
        pull = .94*field*excess*excess/(excess+.005)
        graded = graded + pull[...,None]*np.float32([.715,-.285,.715])
    return graded


def blue_density(source, luma, span, graded):
    """Preserve blue gradients when the original is cool but weakly coloured."""
    r,g,b=source.transpose(2,0,1)
    u,v,w=graded.transpose(2,0,1)
    field=smooth((g-r+.001)/.046)*smooth((b-g-.004)/.048)
    field*=smooth((span-.031)/.078)*smooth((.92-span)/.19)
    field*=smooth((luma-.13)/.18)*smooth((.95-luma)/.14)
    # Ease excess turning both ways. Do not shift already cyan sea water
    # to a fixed sky hue. Keep the brightness of the developed image.
    extent=np.maximum(0.,w-u)
    angle=(g-r)/np.maximum(.02,b-r)
    error=(v-u)-angle*extent
    excess=np.maximum(0.,np.abs(error)-.024*extent)
    back=field*excess*excess/(excess+.006)
    room=np.where(error>0,np.minimum((1.-np.maximum(u,w))/.715,v/.285),
                          np.minimum(np.minimum(u,w)/.715,(1.-v)/.285))
    back=np.sign(error)*np.minimum(back,.98*np.maximum(0.,room))
    result=graded+back[...,None]*np.float32([.715,-.285,.715])
    # Restore the illuminant of pale cloud edges and haze, where a
    # cool sky can otherwise reverse hue after density compression.
    haze=field*smooth((.29-span)/.15)
    # Measure hue at *equal* developed colour span. A large saturation
    # gain on a muted sky is not evidence of a hue error. Keep one scale
    # inside the output gamut instead of clipping individual channels.
    light=luminance(result)
    scale=rgb_span(result)/np.maximum(.02,span)
    scale=np.minimum(scale,light/np.maximum(.001,luma-r))
    scale=np.minimum(scale,(1.-light)/np.maximum(.001,b-luma))
    reference=light[...,None]+(source-luma[...,None])*scale[...,None]
    residual=rgb_span(result-reference)
    amount=.72*haze*smooth((residual-.005)/.032)
    return result+amount[...,None]*(reference-result)


def leaf_density(key, source, luma, span, graded):
    """Restrain *added* green, retaining olive leaves and cyan reflections.

    When red is the second highest channel, a little red turns emerald
    back towards olive. On mint, water and green glass use blue instead.
    Cross-fade near the diagonal and use one gamut scale at constant luma.
    """
    r, g, b = source.transpose(2, 0, 1)
    u, v, w = graded.transpose(2, 0, 1)
    field = smooth((g-b+.006)/.052)*smooth((g-r+.025)/.063)
    field *= smooth(span/.035)*smooth((.96-span)/.18)*smooth((luma-.062)/.14)*smooth((.96-luma)/.16)
    gr = key in ("gr_snap", "positive", "gr_night", "flash", "vivid")
    green = v-np.maximum(u, w)
    excess = np.maximum(0., green-np.maximum(0., g-np.maximum(r, b)))
    shift = field*excess*excess/(excess+(.005 if gr else .009))
    # Some of the gain comes from deepening all the pigments. Keep
    # separation between sun and shade before correcting the hue.
    muted = smooth((.40-span)/.30)
    fraction = (.36 if gr else 0.15)*muted*shift/np.maximum(.038, green)
    fraction = np.minimum(.30, fraction)
    developed = graded+fraction[..., None]*(luminance(graded)[..., None]-graded)
    shift = np.maximum(0., shift-fraction*np.maximum(0., green))
    u, v, w = developed.transpose(2, 0, 1)
    olive = smooth((r-b+0.079)/0.102)
    dr, db = olive, 1.-olive
    # For a pigment at the gamut boundary smoothly adapt the direction
    # instead of cutting the whole correction at the lowest channel.
    # After re-centring, red loses .072*db-.787*dr. Bound that
    # loss by the available red. Do the same for blue. Since shift
    # never exceeds green's lead, neither channel can overtake green.
    inverse = .98/np.maximum(1.e-6, shift)
    dr = np.maximum(dr, (.072*db-u*inverse)/.787)
    db = np.maximum(db, (.213*dr-w*inverse)/.928)
    dy = .213*dr+.072*db
    delta = np.stack((dr-dy, -dy, db-dy), axis=2)
    return developed+shift[..., None]*delta


def preserve_aqua(source, luma, span, graded):
    """Roll off strong hue turns in water and cyan-green pigments."""
    r,g,b=source.transpose(2,0,1)
    # Use broad transitions at the edges of foliage, neutral surfaces and
    # blue skies. This avoids amplifying slight colour noise in a gradient.
    mask=(g>r+.005)&(b>r-.055)&(b<g+.20)&(span<.96)&(luma>.14)&(luma<.97)
    if not mask.any():
        return graded
    src=source[mask]
    out=graded[mask]
    y=luma[mask]
    s=span[mask]
    r,g,b=src.T
    field=smooth((b-r+.055)/.085)*smooth((g-r-.005)/.073)
    field*=smooth((g-b+.20)/.18)*smooth((.96-s)/.18)
    field*=smooth((y-.14)/.085)*smooth((.97-y)/.10)
    # Compare hue at the same channel span. With a strong rotation the
    # fallback chroma may still grow, but must not amplify faint dye noise.
    light=luminance(out)
    extent=np.ptp(out,axis=1)
    basis=src-y[:,None]
    offset=light[:,None]-out
    slope=extent/s
    turn=np.ptp(basis*slope[:,None]+offset,axis=1)
    excess=np.maximum(0.,turn-(.021+.10*s+.055*extent))
    weight=field*excess*excess/np.maximum(1e-7,turn*(excess+.010))
    slope=np.minimum(slope,1.56+.46*smooth((s-.08)/.10))
    slope=np.minimum(slope,light/np.maximum(1e-6,y-np.minimum(r,b)))
    slope=np.minimum(slope,(1-light)/np.maximum(1e-6,np.maximum(g,b)-y))
    result=graded.copy()
    result[mask]=out+weight[:,None]*(basis*slope[:,None]+offset)
    return result


def preserve_foliage(source, luma, span, graded):
    r,g,b=source.transpose(2,0,1)
    # Large rotations of olive and leaf colours can turn natural yellow-green
    # surfaces into cyan. Restore only the excess rotation, holding display
    # luma and the entire green-to-blue separation fixed.
    u,v,w=graded.transpose(2,0,1)
    foliage=smooth((g-b-.014)/.065)*smooth((g-r+.036)/.045)
    foliage*=smooth((.96-span)/.18)*smooth((luma-.045)/.085)*smooth((.97-luma)/.10)
    # Preserve turquoise water and fabrics. Never impose a fixed maximum
    # channel ratio: even an ungraded cyan can exceed a leaf's red deficit.
    foliage*=smooth((r-b+.022)/.050)
    position=(g-r)/np.maximum(.014,g-b)
    tilt=(v-u)-position*np.maximum(0.,v-w)
    excess=np.maximum(0.,tilt-.032-.09*span)
    back=foliage*excess*excess/(excess+.032)
    room=np.minimum((1-u)/.787,np.minimum(v,w)/.213)
    back=np.minimum(back,.98*np.maximum(0.,room))
    return graded + back[...,None]*np.array([.787,-.213,-.213],np.float32)


def night_view(content):
    """Give scoring an invariant light direction. Never flip the final frame."""
    from PIL import ImageStat
    light=content.convert("L")
    if ImageStat.Stat(light).mean[0] >= .39*255:
        return content,False
    w,h=light.size
    # Pair opposite columns exactly, including odd widths. Break ties
    # by chromatic content when both halves have identical luminance.
    if w<2:
        return content,False
    left=ImageStat.Stat(light.crop((0,0,w//2,h))).sum[0]
    right=ImageStat.Stat(light.crop((w-w//2,0,w,h))).sum[0]
    if left==right:
        for y in range(h):
            a=content.crop((0,y,w//2,y+1)).tobytes()
            b=content.crop((w-w//2,y,w,y+1)).transpose(Image.Transpose.FLIP_LEFT_RIGHT).tobytes()
            if a!=b:
                left,right=a,b
                break
    if left<right:
        return content.transpose(Image.Transpose.FLIP_LEFT_RIGHT),True
    return content,False


def reflect_boxes(boxes, width):
    return tuple((width-r,t,width-l,b) for l,t,r,b in boxes)


def with_hints(boxes, hints, size):
    """Supplement missed detections using unpadded, normalized crop evidence."""
    found=list(boxes)
    for box in hints:
        l,t,r,b=(v*size[i%2] for i,v in enumerate(box))
        if r<=l or b<=t or l>=size[0] or t>=size[1] or r<=0 or b<=0:
            continue
        for x,y,u,v in found:
            common=max(0,min(r,u)-max(l,x))*max(0,min(b,v)-max(t,y))
            if common>.55*min((r-l)*(b-t),(u-x)*(v-y)):
                break
        else:
            found.append((l,t,r,b))
    return tuple(found)


def _visible_face_boxes(raw, size):
    """Retain valid geometry verbatim; invalid detector output is not a hit."""
    import math
    import sys
    width, height = size
    result = []
    bad = 0
    for box in raw:
        try:
            left, top, right, bottom = box
            valid = (all(math.isfinite(v) for v in box)
                     and right > left and bottom > top
                     and left < width and top < height and right > 0 and bottom > 0)
        except (TypeError, ValueError, OverflowError):
            valid = False
        if valid:
            result.append(box)
        else:
            bad += 1
    if bad:
        # Do not log face coordinates or photo identifiers.
        print(f"WARNING YuNet discarded {bad} invalid face box(es)", file=sys.stderr)
    return result


def find_faces(view):
    """Retry empty YuNet results at a second scale in the same coordinate frame."""
    import vision
    from PIL import ImageStat
    faces=_visible_face_boxes(vision.infer(view,"yunet"),view.size)
    if not faces and min(view.size)>=32 and ImageStat.Stat(view.convert("L")).mean[0]<.39*255:
        reverse=view.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        faces=reflect_boxes(_visible_face_boxes(vision.infer(reverse,"yunet"),reverse.size),view.width)
    # A side-lit head can fall between detector scales. Preserve every native
    # detection. A second, smaller image costs less than a second full pass.
    # Retry only a missed image, never relax the model score threshold.
    if not faces and max(view.size) >= 360 and min(view.size) >= 100:
        w, h = view.size
        small = view.resize((round(w*.75), round(h*.75)), Image.Resampling.LANCZOS)
        sx, sy = w / small.width, h / small.height
        try:
            retry = _visible_face_boxes(vision.infer(small, "yunet"),small.size)
        except (OSError, RuntimeError, ValueError):
            # A valid first pass is still available. Do not replace it
            # with the detector-unavailable approximation.
            import sys
            print("WARNING secondary face scale unavailable", file=sys.stderr)
            return faces
        faces = [(l*sx,t*sy,r*sx,b*sy) for l,t,r,b in retry]
    return faces


def face_boxes(im, *, unavailable=()):
    """Use a distinct failure value on request. A valid empty result stays ()."""
    if min(im.size)<32:
        return ()
    # Match the scorer's night orientation, then restore output coordinates.
    oriented,flipped=night_view(im)
    view = oriented if max(im.size)<=640 else oriented.resize(
        tuple(max(1,round(v*640/max(im.size))) for v in im.size), Image.Resampling.LANCZOS)
    try:
        found = find_faces(view)
    except Exception as exc:
        # OpenCV also raises cv2.error, which is not a RuntimeError.
        import sys
        print(f"WARNING colour face detector unavailable: {exc}",file=sys.stderr)
        return unavailable
    if flipped:
        found=reflect_boxes(found,view.width)
    return tuple(tuple(c*im.size[i%2]/view.size[i%2] for i,c in enumerate(box))
                 for box in found)


def face_field(size, boxes, y0, rows):
    """Soft union of head ovals in absolute coordinates, including lip corners.

    Do not clip a face rectangle to a tile before computing its centre.
    Keep the mask local to this strip even for very large photographs.
    """
    width, _ = size
    mask = None
    for left, top, right, bottom in boxes:
        cx, cy = (left+right)*.5, (top+bottom)*.5
        rx, ry = (right-left)*.72, (bottom-top)*.66
        if rx<=0 or ry<=0:
            continue
        x = max(0,int(cx-rx))
        y = max(y0,int(cy-ry))
        end = min(width,int(cx+rx)+1)
        stop = min(y0+rows,int(cy+ry)+1)
        if x>=end or y>=stop:
            continue
        if mask is None:
            mask = np.zeros((rows,width),np.float32)
        u = (np.arange(x,end,dtype=np.float32)+.5-cx)/rx
        v = (np.arange(y,stop,dtype=np.float32)+.5-cy)/ry
        patch = mask[y-y0:stop-y0,x:end]
        weight = smooth((1-u*u-(v*v)[:,None])/.58)
        np.maximum(patch,weight,out=patch)
    return mask


def complexion_support(im):
    """Source-only colour support when the face detector cannot run.

    This is not a detector. Use local support for a range of warm and
    rosy complexions rather than declaring all orange pixels to be skin.
    A broad warm wall or sunset must retain the intended colour grade.
    """
    from PIL import ImageFilter
    scale = min(1., 384/max(im.size))
    size = tuple(max(1, round(scale*n)) for n in im.size)
    t = np.asarray(im.resize(size,Image.Resampling.BOX), np.float32)/255.
    r,g,b = t.transpose(2,0,1)
    l = luminance(t)
    span = rgb_span(t)
    light = smooth((l-.047)/.110)*smooth((.998-l)/.062)
    rose = smooth((r-g+.006)/.048)*smooth((r-b+.015)/.066)
    warm = smooth((g-b+.080)/.082)*smooth((.255-(g-b))/.105)
    field = rose*warm*light*smooth((.58-span)/.19)
    if field.max()<.12:
        return np.zeros((im.height,im.width),np.uint8)
    mask = Image.fromarray(np.rint(255*field).astype('uint8'))
    def blur(radius):
        return np.asarray(mask.filter(ImageFilter.GaussianBlur(max(1.,radius*max(size)))),np.float32)/255.
    local = blur(.009)
    area = blur(.054)
    # Extend across eye and nose highlights within a supported patch.
    # Diffuse warm surfaces get only partial protection.
    patch = smooth((local-.045)/.42)
    context = smooth((area-.012)/.175)
    # Skin may be almost the same colour as a lamp-lit room. Only
    # discount a broad field when it also lacks local tonal structure.
    luminance_map = Image.fromarray(np.rint(255*l).astype("uint8"))
    radius = max(1., .044*max(size))
    guide = np.asarray(luminance_map.filter(ImageFilter.GaussianBlur(radius)),np.float32)/255.
    residual = np.rint(255*np.abs(l-guide)).astype("uint8")
    contrast = np.asarray(Image.fromarray(residual).filter(ImageFilter.GaussianBlur(radius)),np.float32)
    flat = 1.-smooth((contrast-3.)/9.)
    guard = np.maximum(field*.92,patch)*(.67+.33*context)
    # Reflected daylight can make a cheek almost neutral. Extend a
    # measured warm patch through a nearby pale highlight or shaded
    # transition, only when a local edge or texture supports it.
    neutral = smooth((.15-span)/.10)*smooth((r-b+.043)/.044)
    soft = smooth((local-.028)/.20)*smooth((area-.009)/.075)
    bridge = neutral*soft*(1.-flat)*smooth((l-.056)/.12)
    guard = np.maximum(guard, .90*bridge)
    guard *= 1.-.73*smooth((area-.72)/.26)*flat
    guard *= light*smooth((.68-span)/.26)
    m = Image.fromarray(np.rint(255*guard).astype('uint8'))
    return np.asarray(m.resize(im.size,Image.Resampling.BILINEAR))


def skin_field(size, hints, y0, base, skin):
    """Warm colours within actual person and hand proposals only.

    The soft margins and absolute coordinates make the result independent
    of the strip size. Do not apply a full-face correction to clothing.
    """
    width,height=size
    rows=len(base)
    field=None
    for l,t,r,b in hints:
        l,t,r,b=l*width,t*height,r*width,b*height
        if b<=y0 or t>=y0+rows or r<=0 or l>=width or r<=l or b<=t:
            continue
        if field is None:
            field=np.zeros((rows,width),np.float32)
        x1,x2=max(0,int(l)),min(width,int(r)+1)
        y1,y2=max(y0,int(t)),min(y0+rows,int(b)+1)
        xx=np.arange(x1,x2,dtype=np.float32)+.5
        yy=np.arange(y1,y2,dtype=np.float32)+.5
        wx=smooth(np.minimum(xx-l,r-xx)/max(1.,.085*(r-l)))
        wy=smooth(np.minimum(yy-t,b-yy)/max(1.,.065*(b-t)))
        patch=field[y1-y0:y2-y0,x1:x2]
        np.maximum(patch,wy[:,None]*wx,out=patch)
    if field is None:
        return None
    red,green,blue=base.transpose(2,0,1)
    rose=smooth((red-np.maximum(green,blue))/.095)*smooth((.14-np.abs(green-blue))/.13)
    warmth=np.maximum(skin,rose)*smooth((.68-rgb_span(base))/.24)
    return field*(.72*warmth)


def subject_field(size, hints, y0, rows):
    """Soft full-person field used to keep environmental colour off clothing."""
    width, height = size
    field = None
    for l, t, r, b in hints:
        l, t, r, b = l*width, t*height, r*width, b*height
        if b <= y0 or t >= y0+rows or r <= 0 or l >= width or r <= l or b <= t:
            continue
        if field is None:
            field = np.zeros((rows, width), np.float32)
        x1, x2 = max(0, int(l)), min(width, int(r)+1)
        y1, y2 = max(y0, int(t)), min(y0+rows, int(b)+1)
        xx = np.arange(x1, x2, dtype=np.float32)+.5
        yy = np.arange(y1, y2, dtype=np.float32)+.5
        # A body detector box is deliberately softened at the boundary. The
        # interior stays protected while hair, hands and clothing edges retain
        # enough room for the requested film look.
        wx = smooth(np.minimum(xx-l, r-xx)/max(1., .14*(r-l)))
        wy = smooth(np.minimum(yy-t, b-yy)/max(1., .10*(b-t)))
        patch = field[y1-y0:y2-y0, x1:x2]
        np.maximum(patch, wy[:,None]*wx, out=patch)
    return field


def protect_face(key, base, colour, mask, *, coherent_face=None):
    """Preserve original illumination, makeup, and fine facial contrast."""
    if mask is None:
        return colour
    delta = colour-base
    dy = luminance(delta)
    if key in MONO_LIGHT:
        light = MONO_LIGHT[key]
        chroma = 0.
    else:
        budget,light = BALANCE[key][-2:]
        # Use change of chroma, not an absolute target skin colour. Pink
        # lips, deep complexions, cool shade and stage lighting all qualify.
        drift = rgb_span(delta)
        # A neutral cheek in shade cannot spend the same colour budget
        # as lipstick or stage lighting. Keep the source illuminant.
        pigment = smooth((rgb_span(base)-.035)/.20)
        budget = budget*(.52+.32*pigment)
        mix = .36+.13*pigment
        # A small RGB change can turn nearly neutral, cool cheeks by
        # several degrees. Charge only the transverse component of the
        # change. Parallel variation still follows the local light.
        rg=base[...,0]-base[...,1]
        bg=base[...,2]-base[...,1]
        cross=rg*(delta[...,2]-delta[...,1])-bg*(delta[...,0]-delta[...,1])
        turn=cross/(rg*rg+bg*bg+.0016)
        # Film print and skin must share the same dye direction. Give an
        # existing pigment more room along the grade while bounding hue turn.
        tolerance = .064
        if key != "film_grit":
            # An existing warmth/coolness or lipstick is part of the
            # lighting and character of the photograph. Keep a modest
            # amount of the surrounding print response if it follows the
            # recorded dye direction; do not make the face a patch pasted
            # from the ungraded photo. Large cross-hue turns and nearly
            # neutral cheeks retain the stricter original protection.
            direction=smooth((.19-np.abs(turn))/.15)
            coherent=direction*(.32+.68*pigment)
            if coherent_face is not None:
                # Only a confirmed face can use the scene-compatible face
                # budget. A soft hand/body hint must not be misclassified
                # as a complete face and spend the same extra allowance.
                coherent*=coherent_face
            mix += .17*coherent
            budget *= 1.+.23*coherent
            tolerance *= 1.+.24*coherent
        if key == "film_grit":
            # Keep the original dye direction on a face. Allow the
            # longitudinal (saturation) component a little more travel,
            # without enlarging the angular budget for hue rotation.
            mix = .66 + .22*pigment
            budget = budget * (1.32 + .40*pigment)
            tolerance = .081
        scale=mix/np.sqrt(1+(mix*255/budget*drift)**2+(mix*turn/tolerance)**2)
        chroma = (delta-dy[...,None])*scale[...,None]
    if key not in MONO_LIGHT:
        light = min(light,6.5 if key=="film_grit" else 11)
        if key == "film_grit":
            # Feather the transition into the print without expanding the
            # high-protection core over hair, sunglasses or sky.
            mask = mask + .14*mask*(1.-mask)
    step = (light/255)*np.tanh(dy*(255/light))
    guarded = base + step[...,None] + chroma
    if key not in MONO_LIGHT:
        # Judge a darkening in the same display luma as the final review.
        # Preserve the original modelling of shaded faces. Compress only the
        # added drop, leaving highlights and intentional brightening alone.
        def display_luma(a):
            return .299*a[...,0] + .587*a[...,1] + .114*a[...,2]
        source = display_luma(base)
        drop = np.maximum(0.,source-display_luma(guarded))
        shade = smooth((.68-source)/.28)
        room = 3./255
        if key != "film_grit":
            # Do not push an already shadowed face below the established
            # readability floor. In printable middle skin tones, though,
            # a small intended density shift should remain linked to the
            # ambient scene rather than be removed from the face alone.
            mild=smooth((.17-np.abs(dy))/.10)
            room=(3.+2.7*coherent*mild*smooth((source-.40)/.14))/255
        guarded += (shade*(drop-room*np.tanh(drop/room)))[...,None]
        # Strong sun and pale skin can change in either direction. Keep
        # both texture and the original warmth by correcting luma only.
        light = smooth((source-.40)/.20)
        change = display_luma(guarded)-source
        # Keep room below the review threshold for the falloff of the
        # oval, resampling and rounding. The central face still has a
        # nonzero slope, even in strong side light.
        knee = .392*QUALITY["face_highlight_change"]/255.
        excess = np.maximum(0.,np.abs(change)-knee)
        correction = np.sign(change)*(excess-knee*np.tanh(excess/knee))
        guarded -= (light*correction)[...,None]
    return colour + mask[...,None]*(guarded-colour)
