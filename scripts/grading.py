import math
import sys
import numpy as np
from rgb_math import rgb_max, rgb_min, rgb_span
import subject_colour
from PIL import Image, ImageFilter, ImageOps
from emulsion import develop
from chromatic_print import separate_dyes
from stock_identity import tone_identity, mono_identity, material_recovery
from stock_response import scene_evidence, scene_response
from stock_response import negative_range, print_blues, print_context, print_density, print_latitude
from stock_response import sky_order, dye_limit, backlit_blue, open_daylight, pigment_support, quiet_fields, stock_finish, film_exposure, film_print, smooth as feather
from colour_balance import face_boxes, face_field, limit_palette, protect_face, skin_field, subject_field, with_hints
from colour_response import rich_print, respond, signature, print_light, print_curve
from photo_config import DEFAULTS, QUALITY
from recipes import BRANDS, COLOUR_FINISH, FINISH, LABELS, LEGACY, MONO, RECIPES, RICH
from safeguards import BAND_ROWS
from render_runtime import worker_count, run_strips
from spatial_effects import (grain_scale_for_size, film_sigmas, film_spatial_compensation,
                             general_spatial_compensation, detail_radius, clarity_window, median_luma_u8)


EFFECT_ROWS = 256


def grain_field(width, start, stop, seed, cluster, coarse_steps=(3, 7), *, scale=1.):
    """Unit variance, independent rows of random knots in absolute coordinates."""
    def layer(step):
        # At small sizes keep a coarse knot visibly wider than one sample.
        # Fine spacing retains a one-sample floor; coarse spacing retains
        # enough support for a handset without reverting to old fixed pixels.
        spacing = max(1.,step*(max(.68,scale) if step>1 else scale))
        def knots(row):
            rng = np.random.default_rng([seed, step, int(row)])
            return rng.standard_normal(int(np.floor((width-1)/spacing))+2, dtype=np.float32)

        def blend(a, b, t):
            return (a*(1-t)+b*t) / np.sqrt((1-t)**2+t**2)

        if spacing == 1.:
            return np.stack([knots(y)[:width] for y in range(start, stop)])
        if scale == 1.:
            # Preserve the original standalone and legacy field at its anchor.
            x = np.arange(width)
            i,dx = x//step,(x%step).astype(np.float32)/step
            grid = np.stack([blend(v[i],v[i+1],dx) for v in
                             (knots(j) for j in range(start//step,(stop-1)//step+2))])
            y = np.arange(start,stop)
            j = y//step-start//step
            return blend(grid[j],grid[j+1],(y%step).astype(np.float32)[:,None]/step)
        x = np.arange(width, dtype=np.float64)/spacing
        i = np.floor(x).astype(np.intp)
        dx = (x-i).astype(np.float32)
        first = int(np.floor(start/spacing))
        rows = []
        for j in range(first,int(np.floor((stop-1)/spacing))+2):
            v = knots(j)
            rows.append(blend(v[i], v[i+1], dx))
        grid = np.stack(rows)
        y = np.arange(start,stop,dtype=np.float64)/spacing
        iy = np.floor(y).astype(np.intp)
        j = iy-first
        return blend(grid[j],grid[j+1],(y-iy).astype(np.float32)[:,None])

    fine = layer(1)
    if not cluster:
        return fine
    step_a, step_b = coarse_steps
    return (np.float32((1-cluster**2)**.5)*fine
            + cluster*(.8*layer(step_a)+.6*layer(step_b)))


def silver_cloud(width, start, stop, seed, sigma):
    """Isotropic unit-RMS noise, with an absolute-coordinate halo per strip.

    Gaussian kernels are normalized by energy rather than by their sum.
    This keeps shadow texture stable without strip-wise renormalization
    or the square grid of a magnified noise tile.
    """
    reach = max(1, int(np.ceil(2.6*sigma)))
    pos = np.arange(-reach, reach+1, dtype=np.float32)
    kernel = np.exp(-.5*(pos/sigma)**2)
    kernel /= np.linalg.norm(kernel)
    noise = np.empty((stop-start+2*reach, width+2*reach), np.float32)
    for j, y in enumerate(range(start-reach, stop+reach)):
        rng = np.random.default_rng([seed, 991, y & 0xffffffff])
        noise[j] = rng.standard_normal(noise.shape[1], dtype=np.float32)
    horizontal = np.zeros((len(noise),width),np.float32)
    for i, weight in enumerate(kernel):
        horizontal += weight*noise[:,i:i+width]
    plane = np.zeros((stop-start,width),np.float32)
    for i, weight in enumerate(kernel):
        plane += weight*horizontal[i:i+stop-start]
    return plane


def film_grain_field(width, start, stop, seed, cluster, *, long_edge=None, guard=None, light=None, scale=None):
    """Silver clumps and a restrained dye layer. Keep the historical grid."""
    if long_edge is None:
        coarse = (2,5)
        neutral = grain_field(width,start,stop,seed+701,cluster,coarse,scale=1. if scale is None else scale)
    else:
        # 6000 px (24 MP at 3:2): kernel FWHM ~2.8 and .8 px. The
        # sampling floor keeps clumps distinct at phone resolution. Energy
        # weights are cluster**2 and 1-cluster**2, not linear percentages.
        span = min(1.5, (long_edge/6000.)**.52)
        sigma = .665+.535*span
        fine_sigma,dye_sigma = .255+.095*span,.49+.22*span
        if scale is not None:
            fine_sigma,sigma,dye_sigma = film_sigmas(long_edge,scale)
        fine = silver_cloud(width,start,stop,seed+701,fine_sigma)
        silver = silver_cloud(width,start,stop,seed,sigma)
        # Soft aggregation in dense regions, without a hard threshold.
        silver = silver+.105*(silver*silver-1.)
        neutral = np.float32(np.sqrt(1.-cluster**2))*fine+cluster*silver
    if long_edge is None:
        channels = np.stack(
            [grain_field(width,start,stop,seed+709+17*i,
                         min(.98,cluster*(.92+.04*i)),coarse,scale=1. if scale is None else scale)
             for i in range(3)],axis=2)
    else:
        # Finer isotropic dye clouds, with zero weighted luminance.
        channels = np.stack([silver_cloud(width,start,stop,seed+709+17*i,
                                          dye_sigma) for i in range(3)],axis=2)
    chroma = channels-(channels@np.array([.213,.715,.072],np.float32))[...,None]
    if long_edge is None:
        return neutral[...,None]+.12*chroma
    neutral = neutral*1.063/np.sqrt(1.+.043*neutral*neutral)
    dye = .205 if light is None else (.174+.048*feather((light-.085)/.15)
                                        -.088*feather((light-.47)/.37))
    if guard is None:
        return neutral[...,None]+np.asarray(dye)[...,None]*chroma
    # Keep fine silver texture. Reduce clumps and coloured specks in the
    # same noise field, without filtering the image or smoothing skin.
    fine_weight = np.float32(np.sqrt(1.-cluster**2))
    # Ease fine speckle more on shaded skin. Share the coarse field
    # with the frame; a new noise sample here makes a visible seam.
    fine_gain = .70 if light is None else .66+.055*feather((light-.22)/.40)
    core = fine_weight*fine_gain*fine + cluster*.375*silver
    core = core*1.063/np.sqrt(1.+.043*core*core)
    return (neutral + guard*(core-neutral))[...,None]+(dye*(1.-.845*guard))[...,None]*chroma


def film_support(source, guide):
    """Measure pigment on the ungraded image, never denoise the photograph.

    A local colour estimate stabilizes the weights in compressed shadows.
    At real edges rely on the recorded pixel, so light from a window or a
    helmet cannot spread the correction over a jaw. All units are sRGB.
    """
    if guide is not None:
        diff = guide-source
        close = 1./(1.+180.*np.sum(diff*diff,axis=2))
        source = source + (.80*close)[...,None]*diff
    r,g,b = source.transpose(2,0,1)
    pigment = feather((r-g+.003)/.069)*feather((r-b-.007)/.078)
    pigment *= feather((g-b+.061)/.07)*feather((.215-g+b)/.096)
    pigment *= feather((r-.065)/.17)*feather((.55-r+b)/.21)
    return pigment


def print_neighbourhood(im):
    """Guide exposure confidence only. Do not smooth any output pixels."""
    small = im.copy()
    small.thumbnail((512,512), Image.Resampling.BOX)
    r,g,b = (np.asarray(small,np.float32)/255.).transpose(2,0,1)
    pigment = feather((r-g+.004)/.025)*feather((r-b+.051)/.049)
    pigment *= feather((.36-g+b)/.12)*feather((.50-r+g)/.12)
    pigment *= feather((np.maximum(abs(r-g),abs(r-b))-.002)/.014)
    cue = Image.fromarray(np.rint(255.*pigment).astype(np.uint8))
    cue = cue.filter(ImageFilter.GaussianBlur(max(1.,max(cue.size)*.007)))
    return cue.resize(im.size,Image.Resampling.BILINEAR)


def film_warm_body(source):
    """Additional support confined to person proposals in strong warm light.

    In orange light channel spread can exceed ordinary skin thresholds.
    Use both warm channel gradients; reject pure reds, yellows and silks.
    This is not used for skin inference on the open background.
    """
    r,g,b=source.transpose(2,0,1)
    rg,gb=r-g,g-b
    ratio=gb/np.maximum(.04,rg)
    amber=feather((rg-.15)/.14)*feather((gb-.035)/.095)
    amber*=feather((ratio-.10)/.25)*feather((1.04-ratio)/.36)
    return amber*feather((.63-rg)/.19)*feather((b-.04)/.16)


def film_head_field(size, boxes, y0, source, *, guide=None, grain=False):
    """Keep exposure, dye and silver on independent response curves.

    The detector is a location prior, not a cut-out. Preserve the protected
    centre even in blue light. Feather into nearby complexions below the
    chin. Work in absolute coordinates so overlapping boxes and strip
    boundaries cannot accumulate corrections or change the random field.
    """
    mask = face_field(size, boxes, y0, len(source))
    if not len(boxes):
        return mask
    pigment = None
    if mask is not None:
        pigment = film_support(source,guide)
        # Retain dark glasses, hair and the rim of a helmet in the print.
        # The centre still gets full exposure protection in mixed light.
        if not grain:
            mask *= 1.-.48*(1.-pigment)*(1.-mask)
    for x,y,r,t in boxes:
        width,height=r-x,t-y
        if min(width,height)<8:
            continue
        left=max(0,int(x-.43*width))
        right=min(size[0],int(r+.43*width)+1)
        top=max(y0,int(y+.16*height))
        bottom=min(y0+len(source),int(t+1.48*height)+1)
        if left>=right or top>=bottom:
            continue
        if mask is None:
            mask=np.zeros(source.shape[:2],np.float32)
        if pigment is None:
            pigment=film_support(source,guide)
        sl=np.s_[top-y0:bottom-y0,left:right]
        u=(np.arange(left,right,dtype=np.float32)+.5-(x+r)*.5)/width
        v=((np.arange(top,bottom,dtype=np.float32)+.5-y)/height)[:,None]
        jaw=feather((1.-(u/.66)**2-((v-.99)/.83)**2)/.78)
        sleeve=feather((1.-(u/.93)**2-((v-1.74)/.74)**2)/.82)
        # The second envelope is weaker and needs credible skin colour.
        # Its overlap never adds a second layer on the jaw.
        reach=np.maximum(.935*jaw,.57*sleeve)
        np.maximum(mask[sl],pigment[sl]*reach,out=mask[sl])
    if grain and mask is not None:
        # Do not carve a smooth oval out of hair, glasses or background.
        # Even very cool faces retain some protection in the core.
        mask *= .33+.67*pigment
    return mask


def film_lights(light, long_edge):
    """Diffuse energy from existing light, with no halos on flat patches."""
    scale = np.arange(256,dtype=np.float32)/255.
    energy = feather((((scale+.055)/1.055)**2.4-.38)/.54)
    point = Image.fromarray(np.rint(255*energy).astype(np.uint8)[light])
    return (np.asarray(point),
            np.asarray(point.filter(ImageFilter.GaussianBlur(max(1.,long_edge*.0032)))),
            np.asarray(point.filter(ImageFilter.GaussianBlur(max(2.,long_edge*.008)))))


def lamp_spill(im, point):
    """A broad warm skirt from existing emitters only, at film scale.

    Integrate the bright core on a small contact print. The long-radius
    term falls off inside already bright subjects and across cool light.
    Limit the radius and avoid a second full-resolution float image.
    """
    size = tuple(max(1,round(n*min(1.,520/max(im.size)))) for n in im.size)
    thumb = np.asarray(im.resize(size,Image.Resampling.BOX),np.float32)
    heat = feather((thumb[...,0]-thumb[...,2]+27.)/45.)
    support = np.asarray(Image.fromarray(point).resize(size,Image.Resampling.BOX),np.float32)
    source = Image.fromarray(np.rint(support*heat).astype('uint8'))
    wide = source.filter(ImageFilter.GaussianBlur(max(1.,.025*max(size))))
    return np.asarray(wide.resize(im.size,Image.Resampling.BILINEAR))


def defocus(photo, mask, radius):
    """Normalized background convolution avoids bleeding faces into scenery."""
    if mask.size != photo.size or mask.mode != "L":
        raise ValueError("focus mask must be L and match content dimensions")
    kernel = ImageFilter.GaussianBlur(radius)
    bg = ImageOps.invert(mask)
    support = np.asarray(bg.filter(kernel))
    # Avoid amplifying rounding noise where the kernel sees almost no background.
    mix = np.minimum(np.asarray(bg), np.clip((support.astype(int)-48)*3,0,255))
    blurred = []
    for band in photo.split():
        weighted = Image.fromarray(np.rint(np.asarray(band,dtype=np.float32)*np.asarray(bg)/255).astype('uint8'))
        mean = np.asarray(weighted.filter(kernel),dtype=np.float32)*255/np.maximum(support,1)
        blurred.append(Image.fromarray(np.rint(np.minimum(mean,255)).astype('uint8')))
    return Image.composite(Image.merge("RGB",blurred),photo,Image.fromarray(mix.astype('uint8')))


def grade(
    im,
    recipe,
    strength=1.0,
    grain_scale=1.0,
    seed=7,
    vignette=1.0,
    spatial=True,
    hdf=0.0,
    drc=0.0,
    clarity=0.0,
    masks=None, legacy=False, original_gamut=False, *, report=None, faces=None, face_unavailable=False, face_hints=(), skin_hints=(), rich=False, _lut=False, finish=False, focus_mask=None, depth_map=None, subject_mask=None, subject_original=False, subject_style="natural",
    film_portrait=DEFAULTS["film_grit_portrait"],
):
    if recipe == "selective":
        if not spatial or _lut:
            raise ValueError("selective requires a spatial mask, no static LUT")
        rendered=subject_colour.render(im,subject_mask,original=subject_original,style=subject_style)
        if report is not None:
            if faces is None:
                faces=with_hints(face_boxes(im),face_hints,im.size)
            report.update(faces=tuple(map(tuple,faces)), skin_hints=skin_hints,
                          rich=False, matte=subject_mask)
        return rendered
    if rich and (legacy or original_gamut):
        raise ValueError("rich requires current gamut and recipes")
    if depth_map is not None and focus_mask is not None:
        raise ValueError("choose one optical mask")
    if (finish or depth_map is not None or focus_mask is not None) and (not spatial or legacy or original_gamut):
        raise ValueError("finish and focus mask require current spatial rendering")
    family = recipe.split("_")[0]
    lift_ratio, shoulder, texture, cluster, blur_ratio = FINISH.get(family, FINISH["gr"])
    protect = finish and recipe not in ("standard", "hicontrast")
    finish = finish and recipe in BRANDS
    r = LEGACY.get(recipe, RECIPES[recipe]) if legacy else RECIPES[recipe]
    if _lut and spatial:
        raise ValueError("LUT sampling requires spatial=False")
    w, h = im.shape[1::-1] if _lut else im.size
    src = np.asarray(im)
    strip_rows = BAND_ROWS.get()
    cache = {} if masks is None else masks

    def shared(key, make):
        if key not in cache:
            cache[key] = np.asarray(make())
            cache[key].setflags(write=False)
        return cache[key]

    protect_regions = spatial and not (legacy or original_gamut or recipe == "standard")
    if protect_regions and faces is None:
        def detect():
            found = face_boxes(im, unavailable=None)
            cache["face_unavailable"] = np.bool_(found is None)
            return () if found is None else found
        faces = shared("grading_faces", detect)
        face_unavailable = bool(cache.get("face_unavailable", False))
        if face_hints:
            faces=with_hints(faces,face_hints,im.size)
    if protect_regions and recipe not in MONO and report is not None:
        # Geometry is for the in-memory review only. Never attach boxes to output files.
        report.update(faces=tuple(map(tuple,faces)), skin_hints=skin_hints, rich=rich,
                      matte=subject_mask)
        if recipe=="film_grit":
            report["face_detector_available"]=not face_unavailable
    fallback = None
    if (protect_regions and rich and recipe not in MONO and face_unavailable
            and not len(faces) and not skin_hints):
        # An unavailable model (including a failed native load) is different
        # from a successful run finding no faces in a landscape.
        from colour_balance import complexion_support
        fallback = shared("complexion", lambda: complexion_support(im))
    current_film = recipe == "film_grit" and not (legacy or original_gamut)
    if current_film and protect_regions:
        # The face proposals above belong to the audit, crop and selection.
        # Never turn them into a second colour or grain layer in body_only.
        # Keep the original hints and the shared detector cache untouched.
        if film_portrait not in ("body_only", "body_face"):
            raise ValueError("unknown film_grit portrait mode")
        if report is not None:
            report["film_portrait"]=film_portrait
            report["body_hand_regions"]=len(skin_hints)
        if film_portrait=="body_only":
            faces=()
    film_guide = None
    if current_film and protect_regions and len(faces):
        # Cache source evidence only. Candidate trials can have different boxes.
        film_guide = shared("film_guide",lambda: im.filter(
            ImageFilter.GaussianBlur(min(3.,max(1.,min(w,h)/640.)))))
    if spatial:
        light = shared("light", lambda: im.convert("L"))

        def blur(threshold, radius):
            return Image.fromarray(np.maximum(light, threshold) - threshold).filter(
                ImageFilter.GaussianBlur(radius)
            )

        if finish or recipe == "canon_detail":
            fine_radius = .85 if recipe == "film_grit" or legacy or original_gamut else detail_radius(.85,w)
            fine = shared(("fine",fine_radius), lambda: im.convert("L").filter(ImageFilter.GaussianBlur(fine_radius)))
        if recipe == "gr_night":
            night_radius = 1. if legacy or original_gamut else detail_radius(1.,w,.75)
            smooth_rgb = shared(("night_rgb",night_radius), lambda: im.filter(ImageFilter.GaussianBlur(night_radius)))
        if recipe == "hdrtone":
            hdr_local = shared("local", lambda: im.convert("L").filter(
                ImageFilter.GaussianBlur(max(3, min(w, h)/45))))
        if current_film:
            point, bloom, ring = shared("film_lights",lambda: film_lights(light,max(w,h)))
            spill = shared("film_spill",lambda: lamp_spill(im,point))
        elif recipe not in MONO and (recipe not in LABELS or recipe == "film_grit"):
            halo = shared("halo", lambda: blur(180, max(2, w / 180)))
            tail = shared("tail", lambda: blur(205, max(9, w / 36)))
            halation = shared("halation", lambda: blur(205, max(3, w / 110)))
    paper = spatial and not (original_gamut or legacy or recipe in MONO or recipe == "standard")
    support = None
    if paper and rich and recipe in ("positive", "gr_snap", "vivid", "gr_night"):
        support = shared("gr_pigments", lambda: pigment_support(src))
    latitude,cool_field = (0.,0.)
    if paper and rich and recipe in ("film_grit","gr_snap","fuji_chrome"):
        latitude,cool_field = shared("print_context",lambda: print_context(src))
    environment = None
    if rich and protect_regions and not current_film:
        environment = shared("scene_evidence",lambda: scene_evidence(src))
    film_span = 0.
    nearby = None
    if paper and rich and current_film:
        film_span = float(shared("negative_range",lambda: negative_range(src)))
        if film_span and skin_hints:
            nearby = shared("print_neighbours",lambda: print_neighbourhood(im))
    landscape = None
    if paper and rich and recipe in ("gr_snap", "fuji_chrome"):
        air, grass = shared("gr_pigments", lambda: pigment_support(src))
        stride = max(1,max(w,h)//256)
        day = float(feather((float(light[::stride,::stride].mean())-76.)/35.))
        sky = day*air
        if recipe == "fuji_chrome":
            sky = max(sky,backlit_blue(src))
        # A bright overcast landscape has foliage but little blue sky.
        # Avoid multiplying two weak signals into a near-zero correction.
        surround = air*grass
        wider = max(air,grass)*latitude
        middle = day*(surround+.47*wider*(1.-surround))
        if recipe=="fuji_chrome":
            sky=max(sky,latitude*grass*float(feather(air/.15))*.83)
        if max(sky,middle) > 0:
            landscape = (max(sky,middle),middle)
    if paper:
        settings = film_exposure(light) if current_film else print_light(recipe,light,src)
    if spatial:
        # Fixed pixel decimation can lock onto periodic textile or building
        # detail at a particular delivery resolution. Preserve Film Grit
        # and the explicit historical rendering paths exactly.
        midpoint = (np.median(light[::8,::8]) if recipe == "film_grit" or legacy or original_gamut
                    else median_luma_u8(light))
        dark = np.clip((110-midpoint)/85,0,1)
    else:
        dark = 0.0
    rng = np.random.default_rng([seed, 0])
    result = np.empty_like(src)
    x2 = np.linspace(-1, 1, w, dtype=np.float32) ** 2
    y2 = np.linspace(-1, 1, h, dtype=np.float32) ** 2
    unit = lambda z: np.clip(z, 0, 1)
    dusk = recipe in ("bluehour", "golden")
    if spatial and (dusk or recipe in ("positive","sony_fl")):
        guide = shared(
            "guide", lambda: im.filter(ImageFilter.GaussianBlur(max(2, w / 160)))
        )
        height = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    workers=worker_count((w,h),strip_rows,eligible=spatial and not (legacy or original_gamut or _lut))
    if spatial and w*h>=2_000_000:
        print(f"render_workers={workers} band_rows={strip_rows}",file=sys.stderr)

    def tone_band(start):
        rows = slice(start, start + strip_rows)
        a = src[rows].astype(np.float32) / 255
        red, green, blue = a.transpose(2, 0, 1)
        l = 0.213 * red + 0.715 * green + 0.072 * blue
        skin = (
            unit((red - green) * 14)
            * unit((green - blue) * 20)
            * unit((0.42 - red + green) * 8)
        )
        # Shadowed skin has small absolute RGB differences.
        skin = np.maximum(
            skin,
            unit((red - green + 0.004) * 56)
            * unit((red - blue) * 31)
            * unit((0.34 - l) * 8)
            * unit((0.22 - red + green) * 10),
        )
        # Build the oval only for this strip. Do not reuse a full-frame
        # face field from a trial with different hints in the same cache.
        field = None
        if protect_regions and len(faces):
            field = (film_head_field((w,h),faces,start,a,
                                     guide=film_guide[rows].astype(np.float32)/255.) if current_film
                     else face_field((w,h), faces, start, len(a)))
        olive = unit((green - blue) * 10) * unit((green - red + 0.045) * 10)
        cool = unit((blue - red) * 7) * unit((blue - green + 0.04) * 9)
        accent = unit((red - np.maximum(green, blue)) * 6)
        neutral = unit(1 - (rgb_max(a) - rgb_min(a)) / 0.18)
        # Film Grit separates an existing colour field.  It must not paint a
        # copper/teal cast onto nearly neutral grey, white fabric or mist.  A
        # soft chroma gate keeps the reference palette visible in real colour
        # while preserving the neutral-axis contract used by all recipes.
        film_colour_gate = (
            unit((rgb_max(a) - rgb_min(a) - 0.045) / 0.100)
            if recipe == "film_grit" else 1.0
        )
        white = neutral * unit((l - 0.61) / 0.26)
        if recipe == "alpine":
            olive *= 0.34
            cool *= 0.58
        # Preserve shadow steps on already dark inputs and reserve white headroom.
        depth = (1 - 0.68 * dark) * (1 - 0.72 * skin)
        tone = l * (1 + (2 ** (r["ev"] / 2.2) - 1) * depth * (1 - l * l))
        # Sigmoid tone mapping (darktable filmic/sigmoid inspired): compress
        # luminance only, hue preserved by chroma scaling below; soft toe/shoulder.
        # Avoid the distinct scalar and AVX float32 exp approximations.
        # Preserve the original 8-bit and legacy rendering paths verbatim.
        exponent = -(l - .52) * (2.2 + 3.4 * r["s"])
        exp = (np.exp(exponent) if legacy or original_gamut
               else np.exp(exponent, dtype=np.float64).astype(np.float32))
        sig = 1 / (1 + exp)
        sig = (sig - 1 / (1 + np.exp(0.52 * (2.2 + 3.4 * r["s"])))) / (
            1 / (1 + np.exp(-0.48 * (2.2 + 3.4 * r["s"])))
            - 1 / (1 + np.exp(0.52 * (2.2 + 3.4 * r["s"])))
        )
        tone += depth * (
            0.45 * r["s"] * l * (1 - l) * (l - 0.52)
            + 0.55 * (np.clip(sig, 0, 1) - l) * r["s"]
        )
        tone *= 1 - 0.13 * olive - 0.07 * cool
        tone = np.clip(tone + r.get("tk", 0) * (1 - np.abs(l - 0.5) * 2), 0, 1)
        sat = r["sat"] + 0.35 * accent + 0.32 * cool - 0.46 * olive
        sat += (1 - sat) * skin * 0.88
        if recipe in MONO:
            sat = sat * 0
        shadow = (
            unit((0.63 - l) / 0.42) * unit(l / 0.16) * r["teal"] * (1 - 0.92 * skin)
        )
        gold = (
            unit((l - 0.27) / 0.46)
            * unit((1 - l) / 0.21)
            * r["warm"]
            * (1 - 0.73 * skin)
            * (1 - 0.88 * cool)
        )
        gold *= 1 - 0.85 * white
        if not (legacy or original_gamut):
            if recipe == "portrait":
                background = (1-skin)*(1-white)
                shadow *= 1+.10*background
                gold *= 1-background*feather((.69-l)/.14)
            elif recipe == "golden":
                gold *= 1-neutral*(1-unit((l-.36)/.37)/np.maximum(.001,unit((l-.27)/.46)))
        if recipe == "film_grit":
            shadow *= film_colour_gate
            gold *= film_colour_gate
        if recipe == "alpine":
            tone += 0.54 * white * (l - tone)
            shadow *= 1 - 0.65 * neutral
        elif recipe == "window":
            # Keep the surround dense while easing compression in the view.
            view = unit((l - 0.18) / 0.44)
            tone += 0.68 * view * (l - tone)
            shadow *= view
            sat += 0.6 * (1 - sat) * neutral
        elif recipe == "negative":
            shadow *= 1 - 0.65 * neutral
            gold *= 1 - 0.65 * neutral
            # Negative-film hue base (not just desaturation): reds retreat
            # from solid-bright to faded vermilion (darker, less blue/purple,
            # a touch of orange), greens turn from yellow toward blue.
            # Skin is excluded so faces keep their colour.
            neg_red = accent * (1 - skin)
            # Only genuinely green, reasonably saturated pixels turn blue;
            # pale cream/yellow walls must not go cyan.
            neg_green = (
                olive
                * (1 - skin)
                * unit((green - np.maximum(red, blue)) * 9)
                * unit(((rgb_max(a) - rgb_min(a)) - 0.06) * 7)
            )
            tone *= 1 - (0.09 if legacy else .045) * neg_red
            sat -= (0.22 if legacy else .11) * neg_red + 0.05 * neg_green
        elif recipe == "neon":
            sat += 0.65 * (1 - sat) * unit((rgb_max(a) - 0.72) / 0.26)
        elif recipe == "portrait":
            tone += 0.34 * skin * (l - tone)
        # Neutral black fabric and lettering have little headroom for teal.
        if recipe != "bleach" or not legacy:
            detail = unit((0.23 - l) / 0.17)
            shadow *= 1 - 0.72 * detail
            tone += 0.42 * detail * np.maximum(l - tone, 0)
        if recipe == "bleach":
            # Preserve lit cloud edges, including the original cool side.
            pale = unit((l - 0.32) / 0.2) * unit((red - blue + 0.12) / 0.12)
            shadow *= 1 - pale
            gold *= 1 - 0.8 * cool
        if spatial and recipe == "positive":
            rr, gg, bb = (guide[rows].astype(np.float32) / 255).transpose(2, 0, 1)
            daylight = (
                unit((0.70 - height[rows]) / 0.6)
                * unit((bb - gg) / 0.12)
                * unit((gg - rr) / 0.12)
                * cool
                * unit((l - 0.19) / 0.16)
            )
            tone *= 1 - 0.025 * daylight
            shadow *= 1 - 0.42 * daylight
            gold *= 1 - 0.35 * daylight
        if spatial and dusk:
            y = height[rows]
            # Include muted cyan skies, fading out before peach clouds.
            upper = unit((0.57 - y) / 0.48)
            rr, gg, bb = (guide[rows].astype(np.float32) / 255).transpose(2, 0, 1)
            sky = (
                upper
                * unit((bb - rr + 0.12) / 0.12)
                * unit((bb - gg + 0.135) / 0.09)
                * unit((gg - rr + 0.025) / 0.048)
                * unit((l - 0.18) / 0.18)
                * unit((0.96 - l) / 0.2)
                * (1 - skin)
            )
            sky *= 0.78 if recipe == "bluehour" else 0.25
            warm = unit((red - blue) * 12) * unit((green - blue) * 20)
            sunset = warm * unit((0.8 - y) / 0.18) * unit((l - 0.45) / 0.23)
            sat += 0.14 * sunset * (1 - 0.88 * skin)
            # Keep reflected amber on pavement and taper teal on neutral asphalt.
            road = unit((y - 0.64) / 0.19) * unit((red - blue + 0.045) / 0.065)
            shadow *= (1 - warm) * (1 - 0.78 * road) * (1 - sky)
            gold *= 1 - sky
            tone *= 1 - 0.13 * sky
        if "lo" in r:
            # Separate contrast pivots at quarter and three-quarter grey.
            u = np.where(l < .5, l, l - .5)
            zone = np.where(l < .5, r["lo"], r["hi"])
            tone = unit(tone + zone * (u - .25) * (16*u*(.5-u)) * (1-.8*skin))
        if recipe in LABELS and recipe not in MONO:
            sat = r["sat"] + (1-r["sat"]) * skin * .85
        if recipe in BRANDS:
            nature = np.maximum(olive, cool)
            if recipe in ("sony_fl", "canon_land", "fuji_velvia"):
                boost = .29 if recipe == "sony_fl" else .12
                sat += boost * nature * (1-skin)
            if recipe in ("fuji_velvia", "fuji_chrome"):
                # Optional in-camera Color Chrome FX Blue inspired density.
                blue_depth = cool * unit((blue-green-.04)*6) * (1-skin)
                tone *= 1 - (.075 if recipe == "fuji_velvia" else .045)*blue_depth
            if spatial and recipe == "canon_detail":
                residual = light[rows].astype(np.float32) - fine[rows]
                # Reject weak noise and strong edges prone to halos.
                gate = unit((np.abs(residual)-2)/4)*unit((32-np.abs(residual))/18)
                tone = unit(tone + .22*residual*gate*(1-.9*skin)/255)
            if recipe in ("sony_in", "gr_mist", "fuji_eterna"):
                tone = .035 + .93*tone
            if finish:
                # Preserve the black point and avoid piling contrast on skin.
                if recipe in ("gr_mist","fuji_eterna","sony_in"):
                    # Reopen midtones without lowering the raised black point.
                    tone += .05*(tone-.48)*4*tone*(1-tone)*(1-.7*skin)
                residual = light[rows].astype(np.float32)-fine[rows]
                band = unit((np.abs(residual)-3)/4)*unit((29-np.abs(residual))/15)
                if recipe not in ("canon_detail","gr_mist","gr_night","fuji_eterna","sony_in"):
                    tone = unit(tone + texture*band*residual*(1-skin)/255)
            if recipe == "canon_portrait":
                lift = .15 if legacy or original_gamut else .15-.07*feather((l-.70)/.22)
                tone = unit(tone + lift*skin*l*(1-l))
            if recipe in ("canon_detail", "fuji_reala", "canon_land"):
                tone = unit(tone / (1-.10*olive-.05*cool))
        if protect:
            floor = l * lift_ratio * unit((.33-l)/.16)
            tone += np.maximum(floor-tone, 0)
            bright = np.maximum(tone-.72,0)
            tone -= shoulder * bright**2
            # Reintroduce source slope into already clipped shoulders.
            tone += unit((bright-.16)/.12) * .12 * (l-tone)
        if recipe == "softmono":
            tone = .06 + .88*l
        elif recipe == "hicontrast":
            tone = unit((l - .5)*1.68 + .48)
        elif recipe == "hdrtone":
            tone = l + .75*l*(1-l)*(.5-l)
            if spatial:
                detail = (light[rows].astype(np.float32)-hdr_local[rows])/255
                boost = .085*np.tanh(detail*9)*(1-.75*skin)
                if paper and rich:
                    # Roll off detail at the shoulder, before quantisation.
                    boost *= 1.-feather((tone-.76)/.19)*feather(boost/.025)
                tone = unit(tone + boost)
        if spatial and drc and recipe in BRANDS and not legacy:
            # Protect source separation before gamut mapping and quantization.
            floor = .90*l*unit((.32-l)/.18)
            tone += drc*np.maximum(floor-tone, 0)
        chroma = (a - l[..., None]) * sat[..., None]

        night_delta = None
        if spatial and recipe == "gr_night":
            diff = smooth_rgb[rows].astype(np.float32)/255 - a
            dy = diff @ np.array([.213,.715,.072], dtype=np.float32)
            weight = .46*unit((.40-l)/.24)*unit(1-np.abs(dy)*14)
            weight *= unit(1-rgb_max(np.abs(diff))*6)*(1-skin)
            night_delta = (diff-dy[...,None])*weight[...,None]
            chroma += night_delta

        def tint(mask, rgb):
            return mask[..., None] * np.asarray(rgb, dtype=np.float32)

        chroma += tint(shadow, (-0.092, 0.018, 0.088)) + tint(
            gold, (0.119, 0.038, -0.104)
        )
        mid_mask = (
            unit(1 - np.abs(l - 0.48) / 0.34) * (1 - 0.8 * skin) * (1 - 0.7 * cool)
        )
        if recipe == "film_grit":
            mid_mask *= film_colour_gate
        if recipe not in MONO:
            chroma += tint(mid_mask * r.get("mid", 0), (0.052, 0.016, -0.046))
        if recipe == "negative":
            # Greens go blue-leaning instead of olive; reds shift vermilion.
            chroma += tint(olive * (1 - neg_green), (0.075, -0.012, -0.054))
            chroma += tint(neg_green, (-0.034, 0.008, 0.042))
            chroma += tint(neg_red, (-0.018, 0.038, -0.048))
            # Warm brown negative base (reference: stone street, faded warm
            # shadows, bright sky): shadows/mids lean brown, not teal-blue.
            # Cool glass/sky keeps some blue via the cool mask taper.
            brown = (
                unit((0.72 - l) / 0.55)
                * unit(l / 0.10)
                * (1 - 0.75 * cool)
                * (1 - 0.6 * skin)
            )
            chroma += tint(brown, (0.058, 0.026, -0.052))
        elif recipe == "cross":
            # Cross process: shadows go green-cyan, highlights yellow.
            chroma += tint(unit((0.6 - l) / 0.5), (-0.05, 0.075, 0.045))
            chroma += tint(unit((l - 0.55) / 0.4), (0.07, 0.045, -0.09))
            chroma += tint(olive, (-0.03, 0.05, 0.02))
        elif recipe == "print400":
            # Cool paper blacks and warm upper midtones, taper at paper white.
            tone = .019 + .958*tone
            chroma += tint(unit((.44-l)/.36)*(1-skin), (-.018,.009,.016))
            chroma += tint(4*l*(1-l)*l, (.032,.006,-.027))
        elif recipe == "retro":
            # Retro: faded warm wash, lifted milky shadows.
            chroma += tint(unit((0.75 - l) / 0.6), (0.045, 0.02, -0.04))
            chroma += tint(olive, (0.06, -0.01, -0.045))
        elif recipe in MONO or recipe in LABELS:
            pass  # true monochrome: no colour tints at all
        elif recipe == "flash":
            # Direct flash: foreground pops, edges fall to black (vignette
            # handled spatially); keep skin/white foreground clean.
            chroma += tint(olive, (0.075, -0.012, -0.054))
        else:
            chroma += tint(olive, (0.075, -0.012, -0.054))
        if spatial and dusk:
            chroma += tint(sky, (-0.16, -0.014, 0.145))
        if "wb_a" in r:
            # Approximate hue rotation around the grey axis, then two WB axes.
            if "hue" in r:
                turn = np.stack((blue-green, red-blue, green-red), axis=-1)
                hue_gate = film_colour_gate if recipe == "film_grit" else 1.0
                chroma += turn * (r["hue"]*(1-skin)*hue_gate)[..., None]
            amber, magenta = r["wb_a"], r["wb_m"]
            wb_gate = film_colour_gate if recipe == "film_grit" else 1.0
            chroma += tint(4*l*(1-l)*(1-.8*skin)*wb_gate, (amber, -magenta, -amber))
        if finish:
            red_gain, leaf_turn, blue_turn, skin_return = COLOUR_FINISH[recipe]
            if recipe=="sony_fl" and not rich:
                leaf_turn, blue_turn = -.010, .012
            value = unit((l-.07)/.21)*unit((.96-l)/.24)
            strength_map = value*(1-neutral)*(1-skin)
            original = a-l[...,None]
            delta = original * (red_gain*accent*strength_map)[...,None]
            delta += tint(leaf_turn*olive*strength_map, (1.,0.,-.65))
            delta += tint(blue_turn*cool*strength_map, (-.55,.44,0.))
            delta += (original-chroma)*(skin_return*skin*value)[...,None]
            delta -= (delta @ np.array([.213,.715,.072],dtype=np.float32))[...,None]
            # Protect saturated signs and fabrics from a second push by F+.
            span_in = rgb_span(a)
            reserve = 1 - .85*unit((span_in-.46)/.35)
            chroma += delta*reserve[...,None]
            tone,chroma = develop(recipe,a,l,skin,tone,chroma)
        if recipe == "standard":
            tone, chroma = l, a-l[..., None]
        if rich and not current_film and recipe not in MONO and recipe != "standard":
            baseline = rgb_span(chroma)
            span = rgb_max(a) - rgb_min(a)
            weight = unit((span-.04)/.12) * unit((.72-span)/.32)
            weight *= unit((l-.15)/.18) * unit((.90-l)/.18) * (1-skin)
            base_gain, leaf, sky_gain, red_gain = RICH.get(
                recipe, (.07 if r["sat"] < .85 else .12, .06, .04, .04))
            gain = 2.2*(base_gain + leaf*olive + sky_gain*cool + red_gain*accent)
            # Expand along the existing tint, fading before the gamut knee.
            room = np.minimum(tone/np.maximum(.001,-rgb_min(chroma)),
                              (1-tone)/np.maximum(.001,rgb_max(chroma)))
            chroma *= (1 + weight*gain*unit((room-1.12)/.55))[...,None]
        if finish and rich and not current_film:
            # Limit only newly introduced over-saturation in stacked modes.
            rendered_span = rgb_span(chroma)
            allowance = np.maximum(.50,span+.08)
            excess = unit((rendered_span-allowance)/np.maximum(.001,rendered_span))
            chroma *= (1-.65*excess)[...,None]
        print_room=None
        if current_film:
            gain = RICH[recipe] if rich else None
            tone, chroma = film_print(a,l,skin,tone,chroma,gain,settings if paper else 0.)
        elif not legacy and not original_gamut and recipe != "standard":
            tone, chroma = respond(recipe,a,l,skin,tone,chroma,recipe in MONO)
            if recipe not in MONO:
                tone,chroma=signature(recipe,a,l,skin,tone,chroma)
                if paper:
                    tone,chroma=print_curve(settings,l,skin,tone,chroma,
                        (1-skin)*(1-cool)*feather((l-.19)/.15) if recipe=="positive" else 1.)
                if rich:
                    tone,chroma=rich_print(recipe,a,l,skin,tone,chroma)
                tone,chroma=stock_finish(recipe,a,l,skin,tone,chroma,rich,night_delta)
                tone=tone_identity(recipe,a,l,skin,tone,chroma,face=field)
                if rich:
                    chroma,print_room=separate_dyes(recipe,a,l,skin,tone,chroma,True,face=field,return_room=True)
                    chroma = dye_limit(recipe,a,l,skin,chroma,baseline)
                else:
                    chroma=separate_dyes(recipe,a,l,skin,tone,chroma,False,face=field)
                if recipe=="positive":
                    # Keep olive foliage from crossing into yellow.
                    leaf = feather((green-red)/.07)*feather((green-blue-.04)/.12)
                    deficit = np.maximum(0.,8/255-chroma[...,1]+chroma[...,0])
                    chroma += tint(leaf*deficit,(-.715,.213,0.))
            else:
                tone=mono_identity(recipe,l,tone,face=field)
        # Scale all channels together at gamut boundaries to preserve hue.
        scale = np.minimum(
            1,
            np.minimum(
                tone / np.maximum(0.001, -rgb_min(chroma)),
                (1 - tone) / np.maximum(0.001, rgb_max(chroma)),
            ),
        )
        if not (original_gamut or legacy or recipe in MONO or recipe == "standard"):
            # Smooth the last fraction of available chroma along the same RGB ray.
            knee = .90 if r["sat"] >= 1 else .94
            usage = np.maximum(-rgb_min(chroma) / np.maximum(tone, 1e-6),
                               rgb_max(chroma) / np.maximum(1-tone, 1e-6))
            excess = np.maximum(usage-knee, 0)
            mapped = knee + (1-knee)*excess/(1-knee+excess)
            scale = np.minimum(scale, mapped / np.maximum(usage, 1e-6))
        color = tone[..., None] + chroma * scale[..., None]
        if rich and recipe not in MONO and recipe != "standard":
            color = (limit_palette(recipe,a,l,color) if print_room is None else
                     limit_palette(recipe,a,l,color,material_room=print_room))
            if support is not None:
                color = quiet_fields(a, color, support, recipe)
        if paper and recipe=="sony_fl" and not rich:
            color = sky_order(a,color,guide[rows].astype(np.float32),height[rows])
        if spatial and current_film:
            source = point[rows].astype(np.float32)
            glow = np.maximum(0.,bloom[rows]-source)/255.
            fringe = np.maximum(0.,ring[rows]-source)/255.
            flare = tint(glow,(.138,.116,.083))
            flare += tint(fringe*r["halation"]*(1.-.5*hdf),(.37,.139,.024))
            flare += tint(fringe*r["tail"],(.065,.045,.016))
            # Aim the low-key glow into the existing falloff. Preserve
            # white fabric, catchlights, sky and the emitter's own detail.
            haze = np.maximum(0.,spill[rows]-source)/255.
            haze *= (.15+.85*settings)*feather((.80-l)/.45)
            haze = haze/(1.+4.*haze)
            flare += tint(haze*r["halation"],(.55,.299,.090))
            color += flare*(1.-color)
        elif spatial and recipe not in MONO and (recipe not in LABELS or recipe == "film_grit"):
            halo_gain = 1.35 if recipe == "film_grit" else 1.0
            halation_gain = 1.65 if recipe == "film_grit" else 1.0
            color += tint(halo_gain * halo[rows] / np.float32(75), (0.095, 0.069, 0.044)) * (
                1 - color
            )
            color += tint(
                (halation_gain * halation[rows] + np.float32(r["tail"])*(1-.5*hdf)*tail[rows]) / np.float32(50) * r.get("halation", 0) * (0.26 if recipe == "film_grit" else 0.16),
                (0.30, 0.055, 0.012),
            ) * (1 - color)
        edge = ((x2 + y2[rows, None]) * 0.5) ** 2
        protection = np.maximum(skin, unit((0.32 - l) / 0.24))
        if recipe == "standard":
            color = a
        if spatial and current_film:
            # Optical falloff in stops, with a gentle toe for dark fabrics.
            # Apply an exposure ratio so the existing hue is undisturbed.
            stops = .58*vignette*edge*(1.-.65*protection)
            y = np.maximum(0.,color @ np.array([.213,.715,.072],np.float32))
            fall = 1.-np.exp2(-stops/2.4)
            color *= (1.-fall*feather((y-.075)/.13))[...,None]
        elif spatial and recipe != "standard":
            falloff = .42 if recipe=="flash" else .21
            if paper and recipe=="positive":
                falloff -= .09*feather((l-190/255)/.16)*feather((1-rgb_max(color))/.20)
            color *= (
                1
                - falloff
                * vignette
                * edge
                * (1 - 0.75 * protection)
            )[..., None]
        if protect or (paper and rich):
            # Apply the spatial toe guard to R+ even without Finish. Optical
            # falloff can push recorded dark detail below the final black point.
            # A fading additive lift used to reverse the order of dark
            # steps. A rising floor leaves black at zero. Once the print
            # is above the floor, the native curve takes over unmodified.
            guide_y = light[rows].astype(np.float32)/255
            target = guide_y*(.12+1.04/(1.+15.*guide_y))
            current = color @ np.array([.299,.587,.114],dtype=np.float32)
            correction = np.maximum(0,target-current)
            color += correction[...,None]
            if protect and recipe=="portrait":
                # Keep pale daylight and white textiles close to the input
                # chromaticity without flattening the exposure curve.
                weights=np.array([.213,.715,.072],np.float32)
                change=color-a
                drift=change-(change@weights)[...,None]
                pale=unit((l-.52)/.22)*unit((.21-rgb_span(a))/.15)
                blend=np.maximum(.54*pale,.34*skin*unit((l-.2)/.25))
                color-=blend[...,None]*drift
        base = (
            np.repeat(l[..., None], 3, axis=2) if recipe in MONO else a
        )
        if paper and rich and recipe=="sony_fl":
            # In saturated red paint and lamps, limit only a new blue-over-
            # green excess. Keep original magentas, luma and skin intact.
            paint = feather((red-green-.18)/.24)*feather((red-blue-.16)/.26)
            paint *= feather((green-blue+.075)/.075)*(1.-.82*skin)
            excess = np.maximum(0.,color[...,2]-color[...,1]-np.maximum(0.,blue-green)-.012)
            color += (.74*paint*excess)[...,None]*np.float32([0.,.088,-.912])
        if landscape is not None:
            color = open_daylight(a,color,*landscape,recipe)
        body_all = None
        if protect_regions and skin_hints:
            body_all = subject_field((w,h),skin_hints,start,len(a))
        if current_film and paper and rich:
            local = feather((nearby[rows].astype(np.float32)-7.)/51.) if nearby is not None else None
            color = print_density(a,color,film_span,cool_field,body_all,local)
            color = print_blues(a,color)
        if current_film and (latitude or cool_field):
            color = print_latitude(a,color,latitude,cool_field)
        if recipe=="gr_snap" and cool_field:
            # Keep GR blacks and the recorded blue; limit only new density.
            color = print_latitude(a,color,0.,cool_field)
        if environment is not None:
            color = scene_response(recipe,a,color,environment,recipe in MONO)
        if not (legacy or original_gamut or recipe in MONO or recipe in ("standard","film_grit")):
            color=material_recovery(recipe,a,color,l,skin,face=field)
        color = base + strength * (color - base)
        if fallback is not None:
            color = protect_face(recipe,base,color,fallback[rows].astype(np.float32)/255.)
        if protect_regions and (len(faces) or skin_hints):
            actual_face=field if field is not None else 0.
            if skin_hints:
                body=skin_field((w,h),skin_hints,start,a,skin)
                if body is not None:
                    if not (legacy or original_gamut or current_film or recipe in MONO):
                        # An explicitly supplied hand/body hint is high-
                        # confidence geometry, but the skin field remains
                        # spectral and feathered. Keep slightly more room
                        # against stronger current chromatic print dyes.
                        body+=.12*body*(1.-body)
                    field=body if field is None else np.maximum(field,body)
                if body_all is not None and not current_film:
                    body_guard=QUALITY["body_guard"]*body_all
                    field=body_guard if field is None else np.maximum(field,body_guard)
            if current_film and body_all is not None:
                # Keep textiles inside the print curve. Restore only some
                # chroma and do so before the final face and hand guard.
                d = a-color
                dy = .213*d[...,0]+.715*d[...,1]+.072*d[...,2]
                amber = .695*body_all*film_warm_body(a)
                field = amber if field is None else np.maximum(field,amber)
                amount = QUALITY["body_guard"]*.78*body_all
                color += amount[...,None]*(d-dy[...,None])
            coherent_face=None
            if skin_hints and field is not None and not (legacy or original_gamut or current_film or recipe in MONO):
                # Geometry contribution, not absolute mask confidence: a
                # face-only feather must stay exactly as before even if a
                # distant hand hint is also present. Only the additional
                # body/hand share receives the stricter no-face budget.
                coherent_face=np.divide(actual_face,field,
                    out=np.ones_like(field),where=field>0.)
            color = protect_face(recipe,base,color,field,coherent_face=coherent_face)
        if not (legacy or original_gamut or recipe in MONO or recipe == "standard"):
            # One affine correction per pixel preserves hue. Reserve a
            # soft margin only where the source channel still has detail.
            def margin(src, dst):
                room = unit(src * 32)
                if recipe not in BRANDS:
                    # Keep the denser film toe. Smooth only the last four codes.
                    knee = unit(1 - dst * 64)
                    return rgb_max(room * knee * knee)[...,None] / 128
                knee = unit(1 - dst * 32)
                return rgb_max(room * knee * knee)[...,None] / 96
            lift = margin(base, color)
            trim = margin(1-base, 1-color)
            color += (lift*(1-color)-trim*color)*min(1.,strength)
        if recipe == "film_grit" and not current_film:
            # Keep the last printable shadow code after the dense print curve.
            # A zero created by gamut compression is a dead black and loses
            # the texture that the reference stock retains in dark clothing,
            # hair and night backgrounds.
            color = np.maximum(color, 1.0 / 255.0)
        result[rows] = unit(color) if _lut else np.rint(unit(color) * 255).astype(np.uint8)

    run_strips(h,strip_rows,workers,tone_band)
    if _lut:
        return result
    out = Image.fromarray(result)
    if spatial and (hdf or drc or clarity):
        # Keep the DRC float values until clarity has used its rounded guide.
        if drc:
            k = drc * min(1.0, ((light > 242).mean() + (light < 12).mean()) * 6 + 0.25)

        def adjusted(rows):
            arr = result[rows].astype(np.float32) / 255
            if drc:
                lift = 0.03 * k * (1 - arr) * np.clip((0.35 - arr) / 0.35, 0, 1) ** 2
                roll = 0.18 * k * arr * (1 - arr) * np.clip((arr - 0.6) / 0.4, 0, 1)
                arr = np.clip(arr + lift - roll, 0, 1)
            return arr

        def quantize(a):
            return np.rint(np.clip(a, 0, 1) * 255).astype(np.uint8)

        radius = max(3, w / 90)
        window = 3 if recipe == "film_grit" or legacy or original_gamut else clarity_window(w)
        overlap = max(math.ceil(radius * 3) + 4,window//2) if clarity else 0
        processed = np.empty_like(result)
        effect_rows = min(strip_rows,EFFECT_ROWS) if strip_rows<192 else EFFECT_ROWS
        for start in range(0, h, effect_rows):
            end = min(start + effect_rows, h)
            lo = max(0, start - overlap)
            core = slice(start - lo, end - lo)
            arr = adjusted(slice(lo, min(h, end + overlap)))
            if clarity:
                grey = Image.fromarray(quantize(arr)).convert("L")

                def channel(filt):
                    return np.asarray(grey.filter(filt))[core].astype(float)

                blur = channel(ImageFilter.GaussianBlur(radius))
                low = channel(ImageFilter.MinFilter(window))
                high = channel(ImageFilter.MaxFilter(window))
                y = np.asarray(grey)[core].astype(float)
                gain = clarity * 0.55 * np.clip(1 - (high - low) / 60, 0, 1)
                delta = np.clip((y - blur) * gain, low - y, high - y)
                processed[start:end] = quantize(
                    arr[core] + np.clip(delta, -5, 5)[..., None] / 255
                )
            else:
                processed[start:end] = quantize(arr)
        if hdf:
            light_out = np.asarray(Image.fromarray(processed).convert("L"))
            hl = Image.fromarray(np.maximum(light_out, 150) - 150)
            glow = np.asarray(hl.filter(ImageFilter.GaussianBlur(max(4, w / 60))))
            for start in range(0, h, strip_rows):
                rows = slice(start, start + strip_rows)
                arr = processed[rows].astype(np.float32) / 255
                mix = np.clip(glow[rows].astype(np.float32) / 105 * hdf * 0.55, 0, 1)
                processed[rows] = quantize(1 - (1 - arr) * (1 - mix[..., None]))
        out = Image.fromarray(processed)
    if depth_map is not None:
        from optics import aperture
        out = aperture(out,depth_map,min(w,h)*blur_ratio*1.15)
    if focus_mask is not None:
        out = defocus(out,focus_mask,max(.75,min(w,h)*blur_ratio))
    if spatial and grain_scale:
        # Apply grain once, in strips, after all optical effects.
        result = np.asarray(out).copy()
        scale = grain_scale_for_size((w,h)) if not (legacy or original_gamut) else None
        def grain_band(start):
            rows = slice(start, start + strip_rows)
            arr = result[rows].astype(np.float32) / 255
            lum = arr @ np.array([0.213, 0.715, 0.072], dtype=np.float32)
            amp = (
                0.023
                * r["grain"]
                * grain_scale
                * (0.30 + 2.1 * lum * (1 - lum) + 0.55 * (1 - lum) ** 2)
            )
            if current_film:
                # Calibrate in display code values. The coarse part survives
                # downsizing. The last few codes taper only near actual limits.
                resolution = film_spatial_compensation(scale)
                amp = ((.0395-.0230*feather((lum-.264)/.575))*r["grain"]
                       *grain_scale*resolution)
                if cool_field:
                    # Less clumping over already-dim blue surfaces.
                    amp *= 1.-.14*cool_field*feather((.48-lum)/.31)
            elif recipe == "film_grit":
                # The reference stock has an unmistakable coarse grain bed.
                # Keep the luminance coupling and expose the dye-layer colour
                # variation without turning skin or foliage into chroma noise.
                amp *= 1.72
            if recipe != "film_grit" and scale is not None:
                amp *= general_spatial_compensation(scale)
            if protect:
                # Grain should not overwhelm the first few recorded shadow levels.
                amp *= .12 + .88*unit((lum-.018)/.085)
            if recipe in MONO and not (legacy or original_gamut):
                # Preserve the steep B&W curve, but do not let added grain
                # alone erase the first or last few printable tonal steps.
                headroom = np.minimum(lum,1-lum)
                k = unit((headroom-.017)/.080)
                amp *= k*k*(3-2*k)
            if paper:
                # Keep grain within recorded channel headroom.
                headroom=np.minimum(rgb_min(arr),1-rgb_max(arr))
                cap = .46 if recipe == "film_grit" else .32
                amp=np.minimum(amp,cap*np.maximum(0,headroom-.003))
            if recipe == "film_grit":
                head = (film_head_field((w,h),faces,start,src[rows].astype(np.float32)/255.,
                                        guide=film_guide[rows].astype(np.float32)/255.,grain=True)
                        if current_film and len(faces) else None)
                if current_film and skin_hints:
                    # Reuse source colours. Never infer skin from the grade.
                    p = src[rows].astype(np.float32)/255.
                    r0,g0,b0 = p.transpose(2,0,1)
                    warm = feather((r0-g0+.01)/.09)*feather((g0-b0+.025)/.095)
                    hands = skin_field((w,h),skin_hints,start,p,warm)
                    if hands is not None:
                        support_body = subject_field((w,h),skin_hints,start,len(p))
                        if support_body is not None:
                            hands=np.maximum(hands,.55*support_body*film_warm_body(p))
                        head = hands if head is None else np.maximum(head,hands)
                if current_film and fallback is not None:
                    # Missing detector: keep conservative, spatially varying
                    # texture on the same support as the colour fallback.
                    head = fallback[rows].astype(np.float32)*(.62/255.)
                field = film_grain_field(w,start,start+len(arr),seed,r["cluster"],
                                         long_edge=max(w,h) if current_film else None,
                                         guard=head,light=lum if current_film else None,scale=scale)
            else:
                field = grain_field(w,start,start+len(arr),seed,
                                    cluster if finish else r["cluster"],
                                    scale=1. if scale is None else scale)[...,None]
            arr += field * amp[..., None]
            if recipe not in MONO and recipe != "film_grit":
                dye = (rng.standard_normal(arr.shape).astype(np.float32) if scale is None else
                       np.stack([grain_field(w,start,start+len(arr),seed+1801+17*i,0.,scale=scale)
                                 for i in range(3)],axis=2))
                arr += dye * (amp * 0.14)[..., None]
            result[rows] = np.rint(unit(arr) * 255).astype(np.uint8)
        # Historical dye generation uses a sequential RNG; only current
        # absolute-coordinate grain can use disjoint parallel bands.
        run_strips(h,strip_rows,workers if scale is not None else 1,grain_band)
        out = Image.fromarray(result)
    return out

