"""Per-pixel print density and colour separation shared by stills and both LUTs."""
import numpy as np

# Midtone lift, contrast pivot, skin return, blue density, green hue, red density.
# Positive leaf shifts retain yellow, negative values lean towards jade.
PROFILES = {
    'positive':       (.010,.060,.23,.034, .025,.028),
    'negative':       (.022,-.018,.22,.009,-.014,.014),
    'gr_snap':        (.010,.073,.24,.029, .014,.023),
    'gr_mist':        (.021,-.028,.29,.009,-.010,.010),
    'gr_night':       (.013,.023,.26,.005,-.009,.012),
    'canon_portrait': (.024,-.012,.44,.010, .009,.006),
    'canon_detail':   (.012,.034,.31,.015, .006,.010),
    'canon_land':     (.009,.043,.26,.026, .014,.012),
    'fuji_chrome':    (.012,.039,.21,.028,-.027,.032),
    'fuji_velvia':    (.006,.056,.33,.023,-.013,.031),
    'fuji_eterna':    (.018,-.026,.20,.012,-.016,.014),
    'fuji_reala':     (.016,.015,.37,.014, .009,.012),
    'sony_fl':        (.010,.046,.29,.026,-.017,.017),
    'sony_in':        (.016,-.019,.32,.010,-.010,.008),
    'sony_sh':        (.019,-.008,.38,.010, .004,.005),
    'sony_vv2':       (.008,.048,.33,.022,-.008,.021),
    'portrait':       (.021,-.010,.42,.012, .006,.008),
    'print400':       (.014,.015,.28,.014,-.009,.016),
    'vivid':          (.006,.035,.30,.022, .012,.023),
    'alpine':         (.009,.037,.25,.016,-.010,.009),
}
BASE = (.009,.012,.18,.007,0.,.007)


def smooth(x):
    x = np.clip(x,0,1)
    return x*x*(3-2*x)


def respond(name, rgb, luma, skin, tone, chroma, mono):
    if mono:
        if name == 'hicontrast':
            # Preserve the steep centre while giving deep shadows printable steps.
            tone = .80*tone + .20*luma
        else:
            slope = {'hardmono':.075,'mono':.044,'softmono':.023}[name]
            tone += slope*4*tone*(1-tone)*(tone-.41)
        return tone,chroma
    lift, slope, restore, depth, turn, dye = PROFILES.get(name,BASE)
    r,g,b = rgb.transpose(2,0,1)
    span = np.ptp(rgb,axis=2)
    mid = 4*tone*(1-tone)
    blue = smooth((b-r)/.32)*smooth((b-g+.05)/.19)
    leaf = smooth((g-b)/.24)*smooth((g-r+.06)/.20)
    red = smooth((r-np.maximum(g,b))/.32)
    complexion = skin*smooth((luma-.06)/.23)*smooth((.68-span)/.28)
    if name=="fuji_chrome":
        # Keep deep blues printable as their luminance approaches black.
        depth *= smooth(luma/.32)
    tone += mid*(lift+slope*(tone-.45)-depth*blue-dye*red*(1-complexion))
    # Suppress warm spill in white clothing without bleaching sunsets.
    clean = smooth((luma-.38)/.44)*smooth((.25-span)/.20)
    if name in ('negative','positive','portrait','gr_snap'):
        clean = smooth((luma-.24)/.49)*smooth((.26-span)/.21)
    neutral = .68 if name.startswith(('sony_', 'canon_')) else .54
    mix = 1-(1-neutral*clean)*(1-restore*complexion)
    chroma += mix[...,None]*(rgb-luma[...,None]-chroma)
    # Change hue at constant luminance. Keep foliage distinct from warm skin.
    chroma += (turn*leaf*mid)[...,None]*np.array([.85,-.17,-.83],np.float32)
    if name in ('positive','portrait'):
        # Prevent an olive grade from flipping green leaves to mustard.
        amount = .38 if name == 'positive' else .51
        chroma += (amount*leaf*mid)[...,None]*(rgb-luma[...,None]-chroma)
    if name == 'fuji_velvia':
        # Reduce electric blue and yellow-green spill without flattening reds.
        grass = leaf*smooth((r-b)/.22)
        chroma += (grass*mid)[...,None]*np.array([-.032,.005,.041],np.float32)
        chroma *= (1-.13*blue-.09*grass)[...,None]
    if name in ('canon_portrait','portrait','fuji_reala'):
        chroma += (complexion*mid)[...,None]*np.array([.006,-.003,.012],np.float32)
    if name.startswith('sony_') or name=='gr_night':
        toe = smooth(luma/.12) if name == "gr_night" else 1.
        tone += .036*mid*toe*smooth((.48-luma)/.36)
        chroma *= (1-.21*smooth((.24-luma)/.20))[...,None]
    if name in ('positive','gr_snap','fuji_chrome','fuji_velvia','sony_vv2'):
        chroma *= (1+.052*mid*(1-complexion)*smooth(span/.19)*smooth((.60-span)/.30))[...,None]
    tone,chroma = print_response(name,rgb,luma,tone,chroma,mid,span,complexion,red,leaf,blue)
    # Separate print whites from the coloured shoulder. Preserve the source
    # illuminant instead of forcing every light fabric to absolute grey.
    if name in PROFILES:
        paper = smooth((luma-.48)/.30)*smooth((.15-span)/.105)
        source = rgb-luma[...,None]
        chroma += (.52*paper)[...,None]*(source-chroma)
        # Smooth highlights only where there is still density to shape.
        shoulder = smooth((luma-.61)/.24)*smooth((1-luma)/.13)
        if name.startswith("canon_") or name=="portrait":
            # Limit added yellow in sunlit complexions; keep the lit cheek luminous.
            skin_light = complexion*shoulder
            chroma += (.28*skin_light)[...,None]*(source-chroma)
            tone += .009*skin_light*(1-tone)
        elif name.startswith("fuji_"):
            # Taper dense dyes towards bright petals and backlit foliage.
            dye = shoulder*smooth(span/.25)*(1-complexion)
            tone -= (.010 if name in ("fuji_chrome","fuji_velvia") else .005)*dye
            chroma *= (1-.055*dye*smooth((span-.26)/.32))[...,None]
        elif name.startswith("sony_"):
            # Quiet low-light colour noise while retaining deliberate neon.
            quiet = smooth((.32-luma)/.24)*smooth((.24-span)/.18)
            chroma += (.27*quiet)[...,None]*(source-chroma)
            chroma *= (1-.10*quiet)[...,None]
        elif name.startswith("gr_") or name in ("positive","negative"):
            # Split cool ambient shade and warm practical lights. Leave skin
            # and neutral shadows alone, and preserve the softer mist toe.
            shade = smooth((.36-luma)/.21)*smooth(luma/.12)
            weight = shade*smooth(span/.18)*(1-complexion)
            strength = .45 if name in ("negative","gr_mist") else 1.
            chroma += (strength*weight*smooth((b-r)/.22))[...,None]*np.array([-.010,.002,.009],np.float32)
            chroma *= (1-.075*shoulder*smooth((r-b)/.25))[...,None]
    # Ease excess chroma in saturated fabrics and signs without clipping a channel.
    excess = np.ptp(chroma,axis=2)-span
    chroma *= (1-.15*smooth(excess/.26)*smooth((span-.28)/.30))[...,None]
    return np.clip(tone,0,1),chroma


def print_response(name,rgb,luma,tone,chroma,mid,span,complexion,red,leaf,blue):
    r,_,b = rgb.transpose(2,0,1)
    # Print highlights should converge toward the input illuminant. Preserve
    # coloured lamps and dyed fabric by fading this correction with RGB span.
    source=rgb-luma[...,None]
    white=smooth((luma-.46)/.38)*smooth((.18-span)/.16)
    neutral_return=.42 if name.startswith(('sony_','canon_')) else .34
    chroma+=(neutral_return*white)[...,None]*(source-chroma)
    # Protect density on both sides of the colour wheel without rotating greys.
    field=mid*smooth(span/.20)*(1-complexion)
    if name in ('positive','gr_snap','negative','gr_mist','gr_night'):
        # GR: separate cool street shadows from warm lit surfaces.
        weight={'positive':1.,'gr_snap':1.,'negative':.55,'gr_mist':.35,'gr_night':.70}[name]
        cool_shadow=field*weight*smooth((.52-luma)/.40)*smooth((b-r+.12)/.30)
        chroma+=cool_shadow[...,None]*np.array([-.016,.003,.017],np.float32)
        tone-=.012*field*weight*(blue+leaf)*smooth(luma/.35)
    elif name.startswith('canon_') or name=='portrait':
        # Retain hue in warm highlights, without pushing skin toward orange.
        lift=.019 if name in ('canon_portrait','portrait') else .009
        tone+=lift*mid*complexion*smooth((.84-luma)/.40)
        chroma+=(.18*complexion*mid)[...,None]*(source-chroma)
        if name=='canon_land':
            tone-=.013*field*blue
    elif name.startswith('fuji_'):
        # Dye density changes luminance separately from colour saturation.
        density={'fuji_chrome':.024,'fuji_velvia':.018,'fuji_reala':.009,'fuji_eterna':.006}[name]
        tone-=density*field*(.8*red+.55*leaf+.35*blue)*smooth(luma/.4)
        chroma*=(1-.09*field*smooth((span-.42)/.35))[...,None]
    elif name.startswith('sony_'):
        # Keep shadow chroma quiet and retain the colour of midtone neutrals.
        chroma+=(.28*mid*smooth((.14-span)/.12))[...,None]*(source-chroma)
        chroma*=(1-.12*smooth((.30-luma)/.25))[...,None]
        tone+=.012*mid*field*smooth((.55-luma)/.36)
    return tone,chroma
