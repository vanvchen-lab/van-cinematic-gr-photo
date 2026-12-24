"""Per-pixel print density and colour separation shared by stills and both LUTs."""
import numpy as np
from colour_balance import smooth, base_density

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
    # Film Grit keeps R+ richness through density separation, not high global
    # saturation. The lower restore and depth values match the muted stock in
    # the moodboard while retaining warm practical lights.
    'film_grit':      (.003,.016,.20,.012,-.012,.015),
    'vivid':          (.006,.035,.30,.022, .012,.023),
    'alpine':         (.009,.037,.25,.016,-.010,.009),
}
BASE = (.009,.012,.18,.007,0.,.007)


def respond(name, rgb, luma, skin, tone, chroma, mono):
    if mono:
        if name == 'hicontrast':
            # Keep a steep centre with distinct printable tones at both ends.
            # The upper slope retains cloud detail before adding spatial grain.
            toe = luma*(.30+.70*np.maximum(0.,1.-luma/.18)**2)
            printable = np.clip(tone,toe,1.-.40*(1.-luma))
            tone = .80*printable + .20*luma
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
    if name == 'film_grit':
        # Rich-v3 remains enabled, but the moodboard's stock is dense and
        # muted. Return richness through separation and texture instead of
        # leaving a digital global saturation boost on blue sky and foliage.
        # Keep the stock's copper/cyan separation away from near-neutral
        # fabric, mist and grey skin. The gate is soft so genuine skin and
        # coloured scenery still receive the film signature.
        film_gate = smooth((span-.045)/.10)
        quiet = (.14 + .20*mid) * (1-.55*complexion)
        # The stock is muted in foliage and blue ambience while warm skin and
        # practical lights stay separated.  Reduce the two environmental
        # fields independently instead of using a global saturation wash.
        green_quiet = .18*leaf*smooth((.72-luma)/.58)*(1-complexion)
        blue_quiet = .10*blue*smooth((.70-luma)/.58)*(1-complexion)
        chroma *= (1-quiet-green_quiet-blue_quiet)[...,None]
        amber = smooth((luma-.44)/.20)*smooth((.98-luma)/.18)*(1-complexion)*film_gate
        chroma += amber[...,None]*np.array([.016,-.003,-.009],np.float32)
        shade = smooth((.42-luma)/.30)*smooth(luma/.14)*(1-complexion)*film_gate
        chroma += shade[...,None]*np.array([-.010,.005,.004],np.float32)
        glow = smooth((luma-.48)/.25)*smooth((.96-luma)/.18)*(1-complexion)*film_gate
        chroma += glow[...,None]*np.array([.020,.002,-.012],np.float32)
        # The portrait references carry a dense print base. Compress the
        # broad middle and upper tones while leaving complexion modelling
        # readable. This is a scene-wide rule and does not depend on a fixed
        # face position or a single sample photograph.
        density = 4*tone*(1-tone)
        # The first portrait pass protected faces correctly but left the
        # whole frame too close to a bright phone capture.  Increase print
        # density on scenery and clothing while keeping a smaller change on
        # complexion so the face remains readable and textural.
        tone -= density*(.135*(1-.60*complexion) + .030*complexion)
        tone -= .082*smooth((tone-.60)/.16)*(1-.72*complexion)
        tone += .010*smooth((.18-luma)/.14)*(1-.70*complexion)
        # Keep skin and hands in a warm, recorded locus while the surround
        # keeps the cool green/cyan shadow separation of the references.
        complexion_warm = complexion*smooth((luma-.07)/.16)*smooth((.86-luma)/.28)
        chroma += complexion_warm[...,None]*np.array([.021,-.007,-.011],np.float32)
        shade = smooth((.46-luma)/.30)*smooth((luma-.045)/.18)*(1-complexion)
        chroma += shade[...,None]*np.array([-.008,.010,.016],np.float32)
        upper = smooth((luma-.48)/.25)*smooth((.98-luma)/.16)*(1-complexion)
        chroma += upper[...,None]*np.array([.016,.002,-.010],np.float32)
    return tone,chroma

# Contrast, exposure lift, chroma gain, shadow and light split, hue twist.
# Offsets are in display RGB before the common gamut and strength stages.
LOOKS = {
    'gr_snap': (.20,-.029,.27,(-19,5,13),(18,3,-19), .12),
    'gr_mist': (-.08,.040,-.12,(-13,7,11),(16,6,-11), .10),
    'gr_night': (.14,.009,.28,(-14,3,23),(23,5,-22), .09),
    'canon_portrait': (.04,.042,.19,(5,-4,8),(17,1,-7),-.07),
    'canon_detail': (.17,.005,.22,(3,-2,8),(16,3,-12),-.05),
    'canon_land': (.13,.008,.32,(-4,0,12),(16,6,-12),-.09),
    'fuji_chrome': (.13,-.021,-.16,(-12,6,12),(12,5,-10), .19),
    'fuji_velvia': (.18,-.016,.39,(7,-6,16),(13,-3,-7),-.13),
    'fuji_eterna': (-.12,.012,-.23,(-14,6,10),(17,5,-12),.09),
    'fuji_reala': (.06,.018,.18,(-7,6,2),(12,0,-6),.12),
    'sony_fl': (.16,-.012,.14,(-12,3,20),(12,6,-15),.16),
    'sony_in': (-.04,.031,-.12,(-5,1,14),(8,0,7),-.12),
    'sony_sh': (-.06,.064,.09,(-12,3,12),(-3,3,10),-.08),
    'sony_vv2': (.16,.005,.36,(-6,-1,13),(7,0,-4),-.06),
    'film_grit': (.04,0,.06,(-12,3,10),(16,5,-10),.04),
}
LINKS = {
    'positive':'gr_snap','negative':'gr_mist','portrait':'canon_portrait',
    'golden':'canon_land','bluehour':'sony_fl','alpine':'sony_vv2',
    'print400':'fuji_reala','window':'gr_mist','vivid':'fuji_velvia',
    'neon':'gr_night','retro':'fuji_chrome','flash':'canon_detail',
    'cross':'gr_snap','cinema_green':'fuji_chrome','cinema_yellow':'gr_night',
    'bleach':'fuji_eterna','hdrtone':'sony_in',
}


def signature(key, rgb, luma, skin, tone, chroma):
    """Separate the palette of coloured surfaces without tinting paper whites."""
    name=LINKS.get(key,key)
    if name not in LOOKS:
        return tone,chroma
    contrast,lift,gain,shade,sun,twist=LOOKS[name]
    amount=.68 if key in LINKS else 1.
    span=np.ptp(rgb,axis=2)
    mid=4*tone*(1-tone)
    ink=smooth((span-.018)/.13)
    # A restrained split remains visible in muted streets and on dark fabric.
    field=amount*mid*(.52+.48*ink)*(1-.88*skin)
    field*=1-smooth((luma-.36)/.21)*(1-ink)
    if name == 'film_grit':
        # Start the creative split only after the source has real colour
        # separation. Neutral paper and grey atmosphere keep their recorded
        # illumination through both ordinary and rich-v3 rendering.
        field *= smooth((span-.045)/.10)
    light=smooth((luma-.24)/.52)
    def tint(values):
        v=np.asarray(values,np.float32)/255
        return v-v@np.array([.299,.587,.114],np.float32)
    split=tint(shade)+light[...,None]*(tint(sun)-tint(shade))
    r,g,b=rgb.transpose(2,0,1)
    turn=np.stack([g-b,b-r,r-g],axis=2)
    turn-=(.299*turn[...,0]+.587*turn[...,1]+.114*turn[...,2])[...,None]
    # Let pale pigments gain more colour than already intense lights.
    reserve=1-.80*smooth((span-.40)/.48) if gain>0 else 1.
    chroma*=1+(gain*reserve*field)[...,None]
    chroma+=field[...,None]*(split+twist*turn)
    if name.startswith('canon_'):
        chroma+=(amount*mid*skin*ink)[...,None]*tint((7,-1,-2))
    if name.startswith('fuji_'):
        # Keep red pigments distinct from lower saturation vegetation.
        red=smooth((r-np.maximum(g,b))/.24)
        chroma+=(field*red)[...,None]*tint((17,-5,1))
    tone+=amount*mid*(lift+contrast*(tone-.50))*(1-.55*skin)
    return np.clip(tone,0,1),base_density(key,span,chroma)


def print_light(key, light, pixels):
    """Estimate how much room the scene has for a print curve and colour accents."""
    stride=max(1, max(light.shape)//256)
    y=light[::stride,::stride]
    low,mid,high=np.percentile(y,[10,50,90])
    span=float(np.ptp(pixels[::stride,::stride],axis=2).mean())
    # Avoid forcing low-key, high-key, fog and high-contrast scenes to one histogram.
    air=float(smooth((high-low-25)/75)*smooth((242-high+low)/85))
    density=float(smooth((mid-44)/54)*smooth((224-mid)/56))
    soft=key in ('gr_mist','negative','fuji_eterna','sony_in','sony_sh','retro','hdrtone','film_grit')
    night=key in ('gr_night','bluehour','neon','cinema_green','cinema_yellow')
    vivid=key in ('alpine','canon_land','fuji_velvia','sony_vv2','vivid')
    strength=air*(.50 if soft else .82 if vivid else 1.)
    # Only strongly coloured frames need a broad reduction. Leave tiny accents vivid.
    mute=(.09 if vivid else .345 if key in ('golden','bluehour') else .205)
    mute*=float(smooth((span-9)/23))
    return (strength,density,mute,night,vivid)


def print_curve(settings,luma,skin,tone,chroma):
    strength,density,mute,night,vivid=settings
    # Smoothly separate the lower midtones from reflected light. A deep toe
    # still keeps detail in dark surfaces. Leave high-key and low-key intent.
    shade=smooth((.64-tone)/.31)
    shine=smooth((tone-.45)/.31)
    shape=4*tone*(1-tone)
    fall=(.021 if vivid else .090)*density*shade*(1-.65*skin)
    rise=(.085 if vivid else .073)*shine*(1-.48*skin)
    tone=tone+strength*shape*(rise-fall)
    if night:
        tone+=strength*.084*shape*smooth((.52-luma)/.36)*(1-density)
    # Roll back excess dye in already colourful scenes and let bright
    # surfaces approach paper white without bleaching isolated accents.
    span=np.ptp(chroma,axis=2)
    amount=mute*(1-.52*skin)*(.76+.24*smooth((span-.06)/.20))
    chroma*=1-amount[...,None]
    return tone,chroma


# R+ controls in sRGB. Contrast pivot, midtone offset, cyan in blues,
# yellow in foliage, warmth in highlights, cool shadows, pigment gain.
RICH_PRINT = {
    'positive':       (.08, .000, .012, .012, .030, .022, .62),
    'gr_snap':        (.21,-.018, .055, .062, .075, .064,1.05),
    'gr_mist':        (-.14,.036, .068, .021, .057, .039, .55),
    'gr_night':       (.12, .014, .013, .023, .083, .078,1.02),
    'canon_portrait': (-.07,.035, .042, .060, .058, .028, .86),
    'canon_detail':   (.12, .006, .018, .034, .035, .012, .84),
    'canon_land':     (.15, .004,-.016,-.012, .048, .033,1.14),
    'fuji_chrome':    (.18,-.020, .096, .086, .044, .053, .52),
    'fuji_velvia':    (.20,-.006,-.028,-.011, .034, .025,1.17),
    'fuji_eterna':    (-.19,.005, .074, .032, .067, .060, .43),
    'fuji_reala':     (.15, .012, .035, .025, .031, .021, .81),
    'sony_fl':        (.19,-.012, .078,-.041, .040, .039, .78),
    'sony_in':        (-.13,.027, .024, .019, .028, .033, .49),
    'sony_sh':        (-.12,.063, .079,-.023,-.015, .025, .57),
    'sony_vv2':       (.09, .032,-.005,-.022, .010, .013,1.08),
    # R+ remains active for Film Grit, but returns restrained pigments so the
    # muted olive/copper palette survives the default rich-v3 path.
    'film_grit':      (.05, .003, .026, .022, .065, .046, .38),
}


def rich_print(key, rgb, luma, skin, tone, chroma):
    """Final R+ separation, shared by the camera pipeline and the 3D LUT."""
    name = key if key in RICH_PRINT else LINKS.get(key, key)
    slope, lift, sea, grass, sun, shade, gain = RICH_PRINT.get(
        name, (.06,.0,.025,.025,.035,.025,.86))
    amount = 1. if key in RICH_PRINT else .72
    r,g,b = rgb.transpose(2,0,1)
    span = np.ptp(rgb,axis=2)
    light = smooth((luma-.15)/.15)*smooth((.94-luma)/.20)
    pigment = smooth((span-.026)/.09)*smooth((.97-span)/.24)
    # Broad warm hues include clouds and orange neon. Return strong pigments
    # gradually, keeping the usual skin locus and shadow skin protected.
    protect = skin * (1-smooth((span-.35)/.22))
    # Extend protection to pink cheeks under cool ambient illumination.
    pink = smooth((r-g)/.085)*smooth((r-b)/.09)*smooth((.25-span)/.12)
    film_active = 1.
    if name == 'film_grit':
        # Keep four recorded colour classes stable at the rich boundary. They
        # cover complexion-like warm neutrals, deep blue shadow, saturated red
        # accents and paper white. This is a general hue/value guard rather
        # than a per-image exception, so rich-v3 can still shape mid-saturation
        # scenery and the film palette remains visible.
        warm_neutral = (r > g+.08) & (g > b+.06) & (r > .55) & (g > .35) & (b > .25) & (r < .95)
        deep_blue = (b > r+.04) & (b > g+.02) & (luma < .22)
        solid_red = (r > g+.35) & (r > b+.35) & (r > .75)
        paper_white = (span < .08) & (luma > .72)
        film_active = (~(warm_neutral | deep_blue | solid_red | paper_white)).astype(np.float32)
        film_active *= (span > .045).astype(np.float32)
    field = light*pigment*(1-np.maximum(protect,pink))*film_active
    split = smooth((luma-.22)/.47)
    warmth = amount*(sun*split-shade*(1-split))
    tone += amount*field*4*tone*(1-tone)*(lift+slope*(tone-.46))
    blue = smooth((b-np.maximum(r,g))/.19)
    amber = smooth((r-b)/.29)*smooth((r-g)/.18)
    leaf = smooth((g-b)/.13)*smooth((g-r+.055)/.13)
    # A blue with no remaining red-channel headroom can only get brighter
    # or change hue. Open the toe slightly before the common gamut compressor.
    tone = tone + field*(.060*blue+.026*leaf)*smooth((.60-tone)/.4)
    # Turn blues towards cobalt, orange towards vermilion and foliage towards jade.
    dr = .022*blue-.039*leaf+.044*amber
    dg = -.035*blue+.023*leaf-.038*amber
    db = .065*blue-.016*leaf-.020*amber
    dr += warmth + amount*grass*leaf
    dg += amount*sea*blue
    db -= warmth + .50*amount*grass*leaf
    shift = np.stack((dr,dg,db),axis=2)
    shift -= (.213*dr+.715*dg+.072*db)[...,None]
    reserve = smooth((.75-np.ptp(chroma,axis=2))/.57)
    chroma += field[...,None]*(shift+chroma*(gain*(.12+.40*reserve))[...,None])
    if name == 'film_grit':
        # rich-v3 must stay visibly active, but Film Grit's stock remains
        # muted after the final R+ pass. Preserve complexion chroma while
        # keeping sky, foliage and neutral fabrics from looking digital.
        film_gate = smooth((span-.045)/.10)
        skin_effect = skin * film_active
        chroma *= (1. - .10*(1.-skin_effect)*film_active)[...,None]
        # The reference portraits carry a restrained copper print bias in
        # faces and skin-bearing midtones.  This is deliberately small and
        # mask-driven, so it cannot recolour the surrounding environment.
        chroma += (skin_effect*smooth((luma-.05)/.16))[...,None]*np.array([.010,-.002,-.006],np.float32)
        # Add the stock's warm upper-mid print density while leaving blue
        # atmospheric shadows available for the cool/warm split.
        mid_atmo = smooth((luma-.16)/.24)*smooth((.92-luma)/.28)
        cool_atmo = smooth((b-np.maximum(r,g))/.22)
        atmo = mid_atmo*(1-.55*cool_atmo)*(1-protect)*film_gate*film_active
        copper = np.array([.022,.004,-.030],np.float32)
        copper -= np.dot(copper,np.array([.213,.715,.072],np.float32))
        chroma += atmo[...,None]*copper
        # Keep the toe open enough to show texture and hair detail.  True
        # blacks stay anchored, while dense shadow steps gain printability.
        toe = smooth((.30-tone)/.22)*smooth((tone-.035)/.12)*film_active
        tone += .016*toe*(1-.45*skin)
    return tone,chroma


