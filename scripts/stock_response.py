"""Reference-guided print colour. All functions operate on float32 strips.

Luma controls print density. Perceptual hue and chroma use the D65 Oklab
matrices (https://bottosson.github.io/posts/oklab/). The ICC boundary and
the LUT domain remain sRGB. No detector or image statistics in static LUTs.
"""
import numpy as np


def smooth(x):
    x = np.clip(x, 0., 1.)
    return x*x*(3.-2.*x)


# The float32 libm kernels differ between operating systems. Evaluate
# the non-polynomial functions in double precision, then round once to
# the working dtype. Use the same path for photos, previews and cubes.
def _power(x, exponent):
    return np.power(x, exponent, dtype=np.float64).astype(x.dtype)


def _root(x):
    return np.cbrt(x, dtype=np.float64).astype(x.dtype)


def _linear(x):
    return np.where(x <= .04045, x/12.92, _power((x+.055)/1.055, 2.4))


def _display(x):
    return np.where(x <= .0031308, 12.92*x,
                    1.055*_power(np.maximum(x, 0.), 1./2.4)-.055)


def lab(rgb):
    r, g, b = _linear(rgb).transpose(2, 0, 1)
    l = _root(.4122214708*r + .5363325363*g + .0514459929*b)
    m = _root(.2119034982*r + .6806995451*g + .1073969566*b)
    s = _root(.0883024619*r + .2817188376*g + .6299787005*b)
    return (.2104542553*l+.793617785*m-.0040720468*s,
            1.9779984951*l-2.428592205*m+.4505937099*s,
            .0259040371*l+.7827717662*m-.808675766*s)


def display(L, a, b):
    def cube(x):
        return x*x*x
    l = cube(L+.3963377774*a+.2158037573*b)
    m = cube(L-.1055613458*a-.0638541728*b)
    s = cube(L-.0894841775*a-1.2914855480*b)
    return _display(np.stack((4.0767416621*l-3.3077115913*m+.2309699292*s,
                              -1.2684380046*l+2.6097574011*m-.3413193965*s,
                              -.0041960863*l-.7034186147*m+1.707614701*s), axis=2))


def _centred(rgb):
    y = .213*rgb[..., 0]+.715*rgb[..., 1]+.072*rgb[..., 2]
    return rgb-y[..., None]


def _sector(x, y, ca, sa, width):
    """Feathered angular response, continuous across the hue wrap."""
    return smooth((x*ca+y*sa-width)/(1.-width))


def film_exposure(light):
    """Ease the midtone curve for existing dark scenes, never for high key."""
    stride = max(1, max(light.shape)//320)
    mid = np.percentile(light[::stride, ::stride], 50)
    return float(smooth((105.-mid)/76.))


def film_print(rgb, luma, skin, tone, chroma, rich_gain, low_key):
    """A single toe and shoulder, with colour density decoupled from exposure."""
    span = np.ptp(rgb, axis=2)
    ink = smooth((span-.012)/.075)
    L, a, b = lab(rgb)
    C = np.hypot(a, b, dtype=np.float64).astype(a.dtype)
    denom = np.maximum(C, .0001)
    u, v = a/denom, b/denom
    leaf = _sector(u, v, -.7431, .6691, .48)
    blue = _sector(u, v, -.5, -.8660, .30)
    # A positive a and negative b describe an existing violet/pink sky.
    # Protect its hue without widening the cyan sector into violet.
    violet = smooth((a-.009)/.036)*smooth((-b-.006)/.035)
    blue *= 1.-.78*violet
    red = _sector(u, v, .8660, .5, .84)
    amber = _sector(u, v, .4226, .9063, .83)
    # A warm costume, sunset or lamp is not itself evidence of a face.
    flesh = skin*smooth((.49-span)/.21)*smooth((luma-.045)/.19)
    lamp = amber*smooth((luma-.36)/.32)
    # The toe is a slope, never a clamp. The shoulder leaves visible detail
    # in windows and lamps. Ease density on a scene already in low light.
    base = np.clip(.83*luma+.17*tone, 0., 1.)
    # Stronger midtone density for daylight. Keep detail in existing
    # pools of low light without changing the toe from image to image.
    curve = base/(1.+(2.54-1.09*low_key)*(1.-base))
    # A shallow toe with nonzero slope, a denser midtone and a rounded
    # shoulder. Raise bright sources relative to their surround, not whites
    # across the whole frame. The derivative stays positive at the endpoints.
    # A deep night scene already has broad black fields. Keep the
    # matte toe but avoid flattening the entire surround into grey.
    toe = .114-.023*low_key
    squared = curve*curve
    tone = toe+(.915-toe)*(curve+.80*(squared*squared)*(1.-curve))
    # Separate light from the surrounding midtones without raising the
    # print ceiling. The last slope remains positive for specular detail.
    tone += (.105+.018*low_key)*smooth((base-.57)/.28)*(1.-smooth((base-.828)/.172))
    # Separate the lit side from shaded clothing in the print itself.
    # This is a global monotone response. It never invents a local key
    # light, lifts someone out of silhouette or relights a detected face.
    body = smooth((base-.065)/.31)*(1.-smooth((base-.47)/.26))
    pool = smooth((base-.20)/.38)*(1.-smooth((base-.68)/.22))
    tone -= (.016-.010*low_key)*body
    tone += (.006+low_key*.060)*pool
    mid = 4.*luma*(1.-luma)
    tone += mid*(.021*flesh+.040*lamp-.023*leaf)*ink

    # Rotate only observed pigments. Avoid hard RGB gates, which caused
    # false edges around a face and unstable interpolation between LUT nodes.
    foliage = .62*leaf*(1.-flesh)
    air = .43*blue*(1.-flesh)
    flame = .38*lamp*(1.-flesh)
    a += foliage*(-.530*C-a)+air*(-.819*C-a)+flame*(.423*C-a)
    b += foliage*(.848*C-b)+air*(-.574*C-b)+flame*(.906*C-b)
    density = .464-.114*blue-.091*leaf+.278*red+.185*amber
    density += (.845-density)*flesh
    density *= 1.-.22*smooth((C-.082)/.14)*(1.-.75*red)*(1.-.72*flesh)
    if rich_gain is not None:
        # The grain stock has just one R+ pass. The four coefficients are
        # the same recipe controls used by the other stocks.
        general, green_gain, sky_gain, red_gain = rich_gain
        field = (smooth((span-.055)/.12)*smooth((.90-span)/.22)
                 *smooth((luma-.16)/.20)*smooth((.89-luma)/.22)*(1.-skin))
        density += field*4.4*(general+green_gain*leaf+sky_gain*blue+red_gain*red)
    shadow = smooth((.50-luma)/.36)
    high = smooth((luma-.42)/.42)
    split = (1.-.82*flesh)*(1.-.46*red)
    # An olive base in coloured shade, never a tint over the gray ramp.
    # Preserve cool window light and the original light on the face.
    a = density*a+split*(-.0066*shadow+.0040*high)
    # Colour belongs to the exposure: a warm practical can glow while
    # overcast skies, cool shirts and sunlit white fabric remain distinct.
    b = density*b+split*(.019*shadow+.057*high*(1.-.93*blue))
    dye = _centred(display(L, a, b))
    developed = .91*dye+.09*_centred(chroma)
    # Neutral-axis chromaticity is defined by the original illumination.
    original = rgb-luma[..., None]
    developed += (.32*violet)[...,None]*(original-developed)
    # Fade the dye smoothly towards the original illuminant in pale
    # highlights. Tiny RGB differences in paper white must stay tiny.
    paper = smooth((luma-.75)/.20)*smooth((.16-span)/.12)
    return tone, original+(ink*(1.-.70*paper))[..., None]*(developed-original)


def camera_print(key, rgb, luma, skin, tone, chroma):
    """Pigment separation at the camera signature stage, before R+."""
    gr = key in ('positive', 'vivid', 'gr_snap', 'gr_night')
    if not gr and key not in ('sony_fl','sony_vv2','canon_portrait','canon_land',
                              'fuji_chrome','fuji_velvia','fuji_reala'):
        return tone, chroma
    r,g,b = rgb.transpose(2,0,1)
    span = np.ptp(rgb,axis=2)
    colour = smooth((span-.085)/.17)
    density = colour*smooth((luma-.055)/.18)*smooth((.96-luma)/.21)
    warm = smooth((r-g-.04)/.19)*smooth((r-b-.06)/.17)
    paint = warm*(1.-skin*smooth((.54-span)/.22))
    green = smooth((g-b-.02)/.17)*smooth((g-r+.055)/.19)*(1.-skin)
    sky = smooth((b-r-.035)/.24)*smooth((b-g+.015)/.11)*smooth((g-r)/.15)
    original = rgb-luma[...,None]
    if gr:
        # Reduce coloured haze in deep shade. Keep reds dense and separate
        # small red-orange pigments from complexions and white lettering.
        shade = smooth((.33-luma)/.29)*(1.-.85*skin)
        chroma += (.36*shade)[...,None]*(original-chroma)
        strength = {'gr_snap':1.,'positive':.85,'vivid':.65,'gr_night':.74}[key]
        field = density*strength
        tone -= field*(.014*paint+.008*green)
        # Open an already saturated sky before the gamut knee. It keeps
        # blue gradients out of the hard red-channel toe, retaining clouds.
        cobalt = sky*smooth((span-.23)/.32)*field
        tone += .058*cobalt*smooth((.82-luma)/.42)
        chroma *= (1.-.070*cobalt)[..., None]
        red = field*paint
        chroma += red[...,None]*(.085*original+np.float32([.016,-.004,-.010]))
        chroma += (field*green)[...,None]*(np.float32([.015,.001,-.012])-.052*chroma)
        # Keep the sky between cyan and violet with a smooth hue limiter.
        chroma += (.17*field*sky)[...,None]*(original-chroma)
    elif key.startswith('sony_'):
        # Keep sunlight blue on FL, retaining the cyan cast in water.
        clear = sky*smooth((b-g-.028)/.13)
        strength = .34 if key=='sony_fl' else .17
        chroma += (strength*density*clear)[...,None]*(original-chroma)
        chroma *= (1.-.045*green*density)[...,None]
    elif key.startswith('canon_'):
        lit = skin*smooth((luma-.30)/.28)*smooth((.58-span)/.29)
        chroma += (.30*lit)[...,None]*(original-chroma)
        tone += .010*lit*(luma-tone)
        if key=='canon_land':
            chroma += (density*green)[...,None]*np.float32([.012,.001,-.009])
    else:
        depth = {'fuji_chrome':1.,'fuji_velvia':.76,'fuji_reala':.48}[key]
        ink = density*depth
        tone -= ink*(.011*paint+.006*green)
        chroma += (ink*green)[...,None]*(np.float32([.012,.002,-.008])-.062*chroma)
        chroma += (.06*ink*paint)[...,None]*original
    return np.clip(tone,0,1),chroma

def stock_finish(key, rgb, y, skin, tone, chroma, rich, night_delta=None):
    '''Guard the final print, after R+ can no longer amplify a hue turn.

    Only compare a channel's relative position within its own colour.
    A common change in display luma is not a hue error. Foliage, blue
    sky and cyan water therefore have different limits.
    '''
    gr = key in ('gr_snap','gr_night','positive','vivid','flash')
    soft = key in ('print400','negative','gr_mist','retro')
    if not (gr or soft or key in ('sony_fl','sony_vv2','fuji_chrome','fuji_velvia',
                                   'fuji_reala','canon_land','canon_portrait')):
        return tone, chroma
    r,g,b = rgb.transpose(2,0,1)
    span = np.ptp(rgb,axis=2)
    original = rgb-y[...,None]
    colour = smooth((span-.042)/.145)
    space = smooth((y-.05)/.17)*smooth((.965-y)/.17)
    protect = skin*smooth((.54-span)/.26)
    pigment = colour*space*(1.-protect)
    if soft:
        # Keep the brown base of Negative, the brighter whites of Print
        # and the lower contrast of Mist. No second Film Grit toe or grain.
        amount = {'print400':1.,'negative':.82,'gr_mist':.64,'retro':.58}[key]
        dark = smooth((.38-y)/.32)
        bright = smooth((y-.69)/.29)
        tone += amount*(.012*dark-.014*bright)*(1.-.68*protect)
        dye = pigment*amount
        shade = dark*dye
        amber = bright*dye*smooth((r-b+.10)/.24)
        chroma = chroma*(1.-.061*dye)[...,None]
        chroma += shade[...,None]*np.float32([-.003,.003,-.012])
        chroma += amber[...,None]*np.float32([.013,-.002,-.018])
        return np.clip(tone,0,1), chroma
    if gr:
        # Keep the dark response of GR without allowing silver paint and
        # dark cloth to take on the same blue as a lit street sign.
        shade = smooth((.38-y)/.26)*(1.-.78*skin)
        pull = shade*(.30+.50*smooth((.24-span)/.18))
        # Restoring the raw shadow colour here would also put the noise
        # removed by GR Night back into the image. The edge-aware residual
        # contains chroma only and is absent from static LUT sampling.
        shade_reference = original if night_delta is None else original+night_delta
        chroma += pull[...,None]*(shade_reference-chroma)
        # Recover the luminosity lost when a red primary hits the gamut
        # limit. Raising saturation alone makes a clipped red even darker.
        ink = smooth((r-g-.13)/.28)*smooth((r-b-.19)/.32)
        ink *= smooth((g-b+.15)/.20)*pigment
        weight = {'gr_snap':1.,'positive':.80,'gr_night':.75,'flash':.55,'vivid':.65}[key]
        ink *= weight
        tone += ink*(.53*np.maximum(0.,y-tone)+.009)
        target = 1.16*original+np.float32([.026,.004,-.045])
        chroma += (.57*ink)[...,None]*(target-chroma)
    if key == 'canon_portrait':
        # Leave reflected light on skin. Paper white and colourless coats
        # have no pigment for the warm portrait rendering to amplify.
        pale = smooth((y-.60)/.23)*smooth((.17-span)/.12)
        chroma += (.34*pale)[...,None]*(original-chroma)
        # Portrait needs a quieter backdrop than Landscape. Damp only
        # added green dye in coloured leaves, leaving the skin locus alone.
        leafy = smooth((g-b-.025)/.15)*smooth((g-r+.012)/.10)*pigment
        chroma += (.61*leafy)[...,None]*(original-chroma)
        return tone,chroma
    if key not in ('flash','fuji_chrome','fuji_reala'):
        # A sky can be cyan in the source. Cap only the newly introduced
        # rotation, so a blue gradient doesn't acquire a cyan or violet rim.
        sky = smooth((b-g-.035)/.16)*smooth((g-r-.017)/.15)*pigment
        if key in ('positive','vivid') and not rich:
            sky *= .11
        cr,cg,cb = chroma.transpose(2,0,1)
        size = np.maximum(0.,cb-cr)
        position = (g-r)/np.maximum(.02,b-r)
        error = (cg-cr)-size*position
        slack = .038*size
        excess = np.maximum(0.,np.abs(error)-slack)
        fix = sky*np.sign(error)*excess*excess/(excess+.015)
        chroma += (.80*fix)[...,None]*np.float32([.715,-.285,.715])
    # Prevent ochre grass in hard sunlight and neon green in the shade.
    # Restrict the correction to true yellow-green. Keep aqua separate.
    green = smooth((g-b-.04)/.16)*smooth((g-r+.014)/.095)
    green *= smooth((r-b+.10)/.14)*pigment
    if key in ('sony_fl','sony_vv2','canon_land','fuji_velvia'):
        weight = .13
    elif gr:
        weight = .18
    else:
        weight = .11
    cr,cg,cb = chroma.transpose(2,0,1)
    extent = np.maximum(0.,cg-cb)
    desired = np.minimum(.64,(g-r)/np.maximum(.02,g-b))*extent
    yellow = np.maximum(0.,desired-(cg-cr)-.05*extent)
    shift = .77*green*yellow*yellow/(.014+yellow)
    chroma += shift[...,None]*np.float32([-.787,.213,.213])
    chroma *= (1.-weight*green*smooth((extent-.205)/.29))[...,None]
    return np.clip(tone,0,1), chroma

def pigment_support(pixels):
    """Coverage of cool surfaces, measured once before any grading."""
    step = max(1, max(pixels.shape[:2])//240)
    sample = pixels[::step, ::step].astype(np.float32)/255.
    r,g,b = sample.transpose(2,0,1)
    t = .213*r+.715*g+.072*b
    usable = (t>.16) & (t<.87)
    air = usable & (b>g+.024) & (g>r+.02)
    leaf = usable & (g>b+.040) & (g>r-.008)
    return (float(smooth((air.mean()-.028)/.175)),
            float(smooth((leaf.mean()-.025)/.16)))


def backlit_blue(pixels):
    """Look for a broad, lit blue surface above a dark foreground.

    Require both absolute brightness and spatial coverage. A small blue
    lamp, dim night or a blue object low in the frame must not qualify.
    """
    h, w = pixels.shape[:2]
    step = max(1, max(h,w)//192)
    top = pixels[:max(1,(h+1)//2):step,::step].astype(np.float32)
    r,g,b = top.transpose(2,0,1)
    l = .299*r+.587*g+.114*b
    blue = smooth((b-g-4.)/9.)*smooth((g-r-6.)/10.)
    # Count lit blue pixels themselves. A white sign next to a dark
    # blue wall must not turn that wall into a daylight source. The
    # response reaches full strength around sRGB middle grey (120/255).
    lit = smooth((l-88.)/32.)*smooth((237.-l)/22.)
    area = float(smooth(((blue*lit).mean()-.035)/.115))
    return area*float(smooth((np.percentile(l,90)-88.)/32.))


def print_context(pixels):
    """Estimate print latitude, not the time of day, on ungraded sRGB."""
    stride=max(1,max(pixels.shape[:2])//240)
    a=pixels[::stride,::stride].astype(np.float32)
    r,g,b=a.transpose(2,0,1)
    y=.299*r+.587*g+.114*b
    dark,bright=np.percentile(y,[10,90])
    blue=smooth((b-r-12.)/27.)*smooth((b-g-3.)/15.)
    blue*=smooth((y-19.)/30.)*smooth((241.-y)/33.)
    # A blue sky above snow is not enough. Require a sizeable dark region
    # and a dominant cool illuminant. Do not lift a dark night on this cue.
    cool=float(smooth((blue.mean()-.25)/.33)*smooth((64.-dark)/35.)*
               smooth((bright-95.)/48.)*smooth((238.-bright)/39.))
    latitude=float(smooth((y.mean()-70.)/35.)*smooth((bright-118.)/42.)*
                   smooth((bright-dark-34.)/55.))
    return latitude,cool


def scene_evidence(pixels):
    """Continuous evidence of daylight, cool surfaces and foliage, before grading."""
    step = max(1, max(pixels.shape[:2])//256)
    r, g, b = pixels[::step, ::step].astype(np.float32).transpose(2,0,1)
    y = .299*r+.587*g+.114*b
    top = slice(0,max(1, (3*len(y)+3)//4))
    usable = smooth((y-48.)/37.)*smooth((242.-y)/25.)
    sky = smooth((b-g-2.)/10.)*smooth((g-r-3.)/12.)*usable
    field = smooth((g-r+3.)/18.)*smooth((g-b-7.)/21.)*usable
    bright = smooth((y-118.)/51.)
    day = smooth((y.mean()-58.)/36.)*smooth((bright.mean()-.022)/.13)
    return float(day), float(smooth((sky[top].mean()-.012)/.045)), float(smooth((field.mean()-.02)/.16))


def scene_response(key, source, developed, context, mono):
    """Spatial finishing after the stock curve, before strength and portrait review.

    Retain each stock's density, hue and saturation when there is no broad
    source evidence of a problem. No spatial enhancement of local contrast.
    """
    day, air, leaves = context
    r,g,b = source.transpose(2,0,1)
    y = .299*r+.587*g+.114*b
    z = .299*developed[...,0]+.587*developed[...,1]+.114*developed[...,2]
    if day:
        if mono:
            # Preserve deep monochrome blacks. Limit very broad loss in
            # already separated midtones, without opening the black point.
            amount = .40 if key in ("hardmono","hicontrast") else .55
            limit = .20*y+.034
        else:
            amount = .96 if key in ("flash","bleach","cinema_green","cross") else .94
            limit = .084*y+.009
            # Cool, mixed-light scenes already have luminous surroundings
            # and much darker foregrounds. Reserve more of the middle scale.
            limit -= .014*air*y
        over = np.maximum(0.,y-z-limit)
        # Linear in both end points above the knee. Preserve the recorded
        # print shoulder, speculars and any intentional true silhouette.
        weight = day*amount*smooth((y-.064)/.163)
        gain = weight*over*over/(over+.021)
        gain = np.minimum(gain,np.maximum(0.,1.-developed.max(axis=2)))
        developed = developed + gain[...,None]
        z = z+gain
    if mono:
        return developed
    if air or (leaves and key!="alpine"):
        raw = source-y[...,None]
        dye = developed-z[...,None]
        raw_range = np.ptp(source,axis=2)
        strength = np.ptp(developed,axis=2)/np.maximum(.015,raw_range)
        # Preserve low-chroma stocks. Keep a minimum of the original sky
        # direction when a colour split would flip blue through neutral.
        angle = (np.sum(raw*dye,axis=2) /
                 np.maximum(1e-6, np.sqrt(np.sum(raw*raw,axis=2)*np.sum(dye*dye,axis=2))))
        sky = air*smooth((b-g-.005)/.038)*smooth((g-r-.009)/.04)
        move = sky*(.12+.78*smooth((.999-angle)/.055))
        if leaves and key!="alpine":
            excess = developed[...,1]-np.maximum(developed[...,0],developed[...,2])
            excess -= np.maximum(0.,g-np.maximum(r,b))
            greenery = leaves*smooth((g-r+.01)/.07)*smooth((g-b-.025)/.09)
            turn = smooth((.985-angle)/.25)*smooth((raw_range-.042)/.14)
            move += greenery*np.maximum(.64*smooth((excess-.028)/.105),.71*turn)
        move *= smooth((y-.15)/.15)*smooth((.98-y)/.11)
        target = raw*np.clip(strength,.34,1.14)[...,None]
        delta = (target-dye)*move[...,None]
        room = np.where(delta>0.,1.-developed,developed)
        ratio = np.min(room/np.maximum(1e-6,np.abs(delta)),axis=2)
        developed = developed + delta*np.clip(ratio,0.,1.)[...,None]
    # Simultaneous channel compression preserves the dye axis on saturated
    # highlights. Do not spend headroom on already-clipped source channels.
    if key in ("cross","cinema_green","cinema_yellow","flash","retro","hdrtone","golden","neon"):
        z = .299*developed[...,0]+.587*developed[...,1]+.114*developed[...,2]
        if key=="hdrtone":
            # Keep the upper edge of fine highlight contrast on the print.
            cap = .937 + .063*smooth((y-.85)/.15)
            over = np.maximum(0.,z-cap)
            shift = over*over/(over+.006)
            z = z-shift
            developed = developed-shift[...,None]
        dye = developed-z[...,None]
        margin = .019*smooth((source-.01)/.12)*smooth((.99-source)/.12)
        out = np.maximum(margin-developed,developed+margin-1.)
        pressure = np.max(np.maximum(0.,out)/np.maximum(.03,np.abs(dye)),axis=2)
        developed = developed - np.minimum(.48,pressure)[...,None]*dye
    return developed


def negative_range(pixels):
    """Confidence in a broad recorded range, from ungraded sRGB only."""
    step = max(1, max(pixels.shape[:2])//240)
    r, g, b = pixels[::step, ::step].astype(np.float32).transpose(2, 0, 1)
    y = .299*r + .587*g + .114*b
    low, high = np.percentile(y, (4, 96))
    # A flat field, a nearly black exposure or an isolated point light
    # cannot establish the latitude of a negative.
    return float(smooth((high-low-36.)/60.) * smooth((high-65.)/55.))


def print_density(source, developed, span, cool, support=None, local=None):
    """Compress added optical density, leaving dye differences and grain alone.

    The curve is shared by the entire frame. Body/hand proposals can narrow
    the exposure budget for plausible pigments, including neutral mixed light.
    There is no face geometry, relighting or spatial filtering of the output.
    """
    if span <= 0:
        return developed
    r, g, b = source.transpose(2, 0, 1)
    y = .299*r + .587*g + .114*b
    ink = .299*developed[...,0] + .587*developed[...,1] + .114*developed[...,2]
    drop = np.maximum(0., y-ink)
    # A common toe prevents new density from burying shadow separation.
    # The shoulder is allowed progressively more room for print compression.
    budget = .008 + y*(.111 + .101*smooth((y-.20)/.40) - .025*cool)
    if support is not None:
        # Skin under blue illumination can have r ~= b. Avoid turning
        # the whole proposal into a protected rectangle, especially on
        # saturated blue, luminous white, foliage and strong red fabric.
        warm = smooth((r-g+.055)/.056) * smooth((r-b+.098)/.085)
        warm *= smooth((.32-g+b)/.12) * smooth((.56-r+g)/.15)
        # A flat grey panel passing behind a subject must not reveal
        # a rectangle. Neutral support needs nearby pigment evidence.
        if local is not None:
            weak = smooth((np.ptp(source,axis=2)-.012)/.075)
            warm *= np.maximum(weak, local)
        # Open the allowance gradually into the paper shoulder. Fading
        # support abruptly near white can reverse adjacent highlight steps.
        skin_budget = .009 + .007*smooth((y-.40)/.24) + .075*smooth((y-.78)/.22)
        budget += (support*warm)*(skin_budget-budget)
    keep = budget*np.tanh((drop/budget).astype(np.float64)).astype(source.dtype)
    room = np.maximum(0., 1.-developed.max(axis=2))
    return developed + np.minimum(room, span*(drop-keep))[...,None]


def print_blues(source, developed):
    """Keep some separation in blue hour without undoing the green shadow dye."""
    r, g, b = source.transpose(2, 0, 1)
    y = .299*r + .587*g + .114*b
    strength = smooth((b-g-.009)/.057) * smooth((g-r-.009)/.064)
    strength *= smooth((y-.13)/.21) * smooth((.965-y)/.15)
    if not np.any(strength):
        return developed
    # Adjust chroma at fixed display lightness; limit all channels together.
    z = .299*developed[...,0] + .587*developed[...,1] + .114*developed[...,2]
    delta = (source-y[...,None]) - (developed-z[...,None])
    delta *= (.37*strength)[...,None]
    room = np.where(delta>0, 1.-developed, developed)
    ratio = np.min(room/np.maximum(1e-6,np.abs(delta)),axis=2)
    return developed + delta*np.clip(ratio,0.,1.)[...,None]


def print_latitude(source, developed, latitude, cool):
    """Return part of *added* midtone loss. No relighting or dark toe lift."""
    if latitude<=0 and cool<=0:
        return developed
    y=.299*source[...,0]+.587*source[...,1]+.114*source[...,2]
    z=.299*developed[...,0]+.587*developed[...,1]+.114*developed[...,2]
    room=np.maximum(0.,1.-developed.max(2))
    middle=smooth((y-.092)/.25)*smooth((.978-y)/.16)
    # Keep the dense print and light falloff. Less additional density on
    # diffuse bright fabric and in broad blue mixed light.
    paper=smooth((y-.48)/.29)*smooth((.32-np.ptp(source,axis=2))/.25)
    gain=latitude*(.415+.22*paper)+.205*cool
    if cool:
        middle=np.maximum(middle,.64*cool*smooth((y-.045)/.16)*smooth((.46-y)/.14))
    excess=np.maximum(0.,y-z-(.113*y+.022))
    return developed+np.minimum(room,middle*gain*excess)[...,None]


def open_daylight(source, developed, air, field, key):
    """Reduce excess print density in daylight with a broad blue field.

    A dark scene, narrow blue object or flat sky alone cannot lift black.
    Keep the print's chroma density and move only the blue hue toward the
    source in Classic Chrome, where cyan can overwhelm the sky.
    """
    if air <= 0:
        return developed
    r,g,b = source.transpose(2,0,1)
    y = .299*r+.587*g+.114*b
    z = .299*developed[...,0]+.587*developed[...,1]+.114*developed[...,2]
    if key == "fuji_chrome":
        sky = smooth((b-g-.007)/.040)*smooth((g-r-.010)/.044)
        sky *= air*smooth((y-.155)/.16)*smooth((.98-y)/.12)
        raw = source-y[...,None]
        ink = developed-z[...,None]
        ratio = np.minimum(1.10,np.ptp(ink,axis=2)/np.maximum(.035,np.ptp(raw,axis=2)))
        developed = developed + (.90*sky)[...,None]*(raw*ratio[...,None]-ink)
        # Keep some density in backlit skies. Correcting their blue angle
        # alone can leave an almost black band across a bright horizon.
        density = .42*sky*np.maximum(0.,y-z-.08)
        density = np.minimum(density,np.maximum(0.,1.-developed.max(2)))
        developed += density[...,None]
        z += density
        # Return pale outdoor neutrals partway to their recorded colour.
        # Leave lamp warmth and saturated surfaces intact.
        pale = smooth((y-.53)/.23)*smooth((.20-np.ptp(source,axis=2))/.155)
        tint = (developed-z[...,None])-raw
        developed -= (.48*field*pale)[...,None]*tint
    if field <= 0:
        return developed
    mid = smooth((y-.07)/.27)*smooth((.99-y)/.13)
    loss = np.maximum(0.,y-z-.045*y)
    weight = .78 if key=="fuji_chrome" else .66
    lift = (field*weight*mid)*loss
    room = np.maximum(0.,1.-developed.max(2))
    return developed + np.minimum(lift,room)[...,None]


def quiet_fields(source, developed, coverage, key):
    """Reserve pigment density for warm accents on the rich GR print.

    Only expansive foliage or blue fields have a surround effect. A small
    fabric patch should keep its colour and a grey sky should stay grey.
    Shrink distance to the developed neutral axis, leaving luma unchanged.
    """
    air, leaf = coverage
    if not (air or leaf):
        return developed
    r,g,b = source.transpose(2,0,1)
    blue = smooth((b-g-.005)/.060)*smooth((g-r+.012)/.069)
    turf = smooth((g-b-.022)/.084)*smooth((g-r+.034)/.095)
    level = .213*developed[...,0]+.715*developed[...,1]+.072*developed[...,2]
    density = smooth((np.ptp(developed,axis=2)-.100)/.180)
    usable = smooth((level-.064)/.18)*smooth((.97-level)/.15)
    factor = {"positive":.88, "gr_snap":1., "vivid":.64, "gr_night":.45}[key]
    amount = factor*usable*density*np.maximum(air*.145*blue, leaf*.180*turf)
    return developed+amount[...,None]*(level[...,None]-developed)


def dye_limit(key, source, y, skin, chroma, baseline):
    """Limit new density along the chroma ray, once per pixel."""
    if key in ("bluehour","neon","gr_night","cinema_green","cinema_yellow","flash"):
        return chroma
    r,g,b = source.transpose(2,0,1)
    span = np.ptp(chroma,axis=2)
    light = smooth((y-.12)/.18)*smooth((.94-y)/.20)*(1-skin)
    # Pre-boost span estimates ordinary density without a second stock pass.
    excess = .30*smooth((baseline-.25)/.20)*np.maximum(0.,span-baseline-.08)
    if key in ("canon_land","fuji_velvia"):
        leaf = smooth((g-r)/.08)*smooth((g-b-.04)/.12)
        rate = .35 if key=="canon_land" else .25
        local = rate*np.maximum(0.,span-np.ptp(source,axis=2)-20/255)
        excess += leaf*(local-excess)
    return chroma*(1-light*excess/np.maximum(.001,span))[...,None]


def sky_order(source, color, guide, height):
    """Restore only lost blue separation in a contiguous upper blue field."""
    r,g,b = source.transpose(2,0,1)
    rr,gg,bb = guide.transpose(2,0,1)
    field = smooth((.65-height)/.20)*smooth((bb-gg-3)/10)*smooth((gg-rr-4)/12)
    field *= smooth((b-g-.012)/.04)*smooth((g-r-.015)/.045)
    gap = color[...,2]-color[...,1]
    lost = np.maximum(0.,.65*(b-g)-gap)
    mix = field*np.minimum(.45,lost/np.maximum(.001,b-g-gap))
    delta = source-color
    delta -= (.213*delta[...,0]+.715*delta[...,1]+.072*delta[...,2])[...,None]
    return color+mix[...,None]*delta
