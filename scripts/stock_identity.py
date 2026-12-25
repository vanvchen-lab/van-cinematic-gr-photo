"""Distinct current-stock tonal/dye signatures. These are sRGB creative looks.
The fixed-tone curves are source-referred, tapered in very dark and paper
highlights, and never depend on a filename, image category or a reference match.
The pre-existing rich-v3 and gamut knees remain the final dye limits.
"""
import numpy as np

# Each stock: latent pigment gain weight; red/gold/leaf/blue/cyan density
# corrections; neutral lower/upper printing density. Values are peak *linear
# source RGB code fractions* of fixed toe-relative curves, not B/W floor.
# Positive density shifts increase luminosity; negative ones deepen ink.
# The last two deliberately differentiate same R+ chroma stocks with tonal
# properties that even an already-saturated source can show.
SIGNATURE={
#                   boost red    gold   leaf   blue   cyan   lower upper
 'positive':       (1.75,-.035, .022, -.012, -.014, .018, -.025, .017),
 'negative':       (1.20,-.014, .013, -.016,  .008, .024,  .018,-.010),
 'bleach':         (.80, -.017, .010, -.031, -.018,-.008, -.040, .004),
 'golden':         (1.65,-.009, .040, -.008, -.007,-.015, -.011, .013),
 'bluehour':       (1.45,-.009, .009, -.018, -.036, .018, -.028, .008),
 'neon':           (1.55, .015, .021, -.020, -.005,-.023, -.044, .023),
 'portrait':       (1.18,-.014, .015, -.014,  .012, .014,  .006, .012),
 'alpine':         (1.40,-.021, .025,  .021, -.017, .010, -.014, .012),
 'window':         (1.22,-.009, .023, -.016,  .016, .018, -.003, .024),
 'cross':          (1.43,-.014, .019, -.022,  .008,-.014, -.008, .016),
 'retro':          (1.12,-.014, .024, -.013,  .012, .018, -.022,-.014),
 'flash':          (1.45,-.028, .013, -.016, -.014, .008, -.039, .016),
 'vivid':          (2.05,-.023, .032, -.011, -.026,-.004, -.023, .019),
 'hdrtone':        (1.12,-.009, .012,  .004, -.014, .008,  .000,-.010),
 'cinema_yellow':  (1.52,-.012, .028,  .009, -.014, .011, -.017, .019),
 'cinema_green':   (1.40,-.020, .011, -.023, -.018, .011, -.025, .009),
 'gr_snap':        (1.72,-.024, .029, -.012, -.021, .010, -.039, .014),
 'gr_mist':        (.80, -.008, .013,  .011,  .013, .020,  .013,-.012),
 'gr_night':       (1.55, .017, .025, -.014, -.026,-.021, -.008, .016),
 'sony_fl':        (1.45,-.021, .018, -.020, -.022, .022, -.027, .009),
 'sony_in':        (.60, -.016, .013, -.012,  .014, .009,  .013,-.012),
 'sony_sh':        (1.04,-.007, .016,  .006,  .017, .018,  .018, .005),
 'sony_vv2':       (1.88,-.021, .031, -.012, -.019,-.006, -.010, .022),
 'canon_portrait': (1.15,-.005, .015, -.017,  .012, .014,  .007, .013),
 'canon_detail':   (1.15,-.010, .014,  .012,  .015, .009, -.011,-.008),
 'canon_land':     (1.72,-.019, .030, -.018, -.029, .005, -.020, .012),
 'fuji_chrome':    (1.04,-.016, .014, -.020, -.023, .016, -.034, .006),
 'fuji_velvia':    (1.88,-.027, .033, -.014, -.025, .005, -.026, .019),
 'fuji_eterna':    (.55, -.010, .013,  .014,  .013, .017,  .014,-.016),
 'fuji_reala':     (1.23,-.011, .020, -.009, -.014, .008, -.010, .009),
 'print400':       (1.24,-.014, .025, -.012,  .007, .015, -.014, .018),
}

# Signed angular differences measured on each stock's existing dye ray.
# Columns red, gold, leaf-light/leaf-shadow, blue, cyan. Positive points
# towards the next component after R/G/B cyclic rotation; negative reverses.
# These are not one saturation knob and there is no device RAW calibration.
HUE_IDENTITY={
 'positive':(-.090,-.060,.075,-.035, .025),
 'negative':(-.020,-.045,-.070,.060, .052),
 'bleach':  (-.025,-.025,.035,.025, .018),
 'golden':  (-.055,-.090,.045,.030, .015),
 'bluehour':(-.025,-.035,-.025,.075,-.030),
 'neon':    (.045,-.020,-.035,-.045, .055),
 'portrait':(-.018,-.028,-.025,.018, .015),
 'alpine':  (-.030,-.060,.090,-.060, .025),
 'window':  (-.018,-.040,.015,.045, .040),
 'cross':   (.030,-.055,-.035,.040, .055),
 'retro':   (-.025,-.045,.020,.035,.035),
 'flash':   (-.045,-.015,.055,-.045, .018),
 'vivid':   (-.085,-.065,.080,-.070, .025),
 'hdrtone': (-.020,-.020,.035,-.020,.015),
 'cinema_yellow':(-.018,-.090,.040,.045,.020),
 'cinema_green':(-.035,-.020,-.060,.065,.025),
 'gr_snap': (-.075,-.055,.065,-.030,.025),
 'gr_mist': (-.012,-.025,.015,.035,.025),
 'gr_night':(.018,-.030,-.035,.070,.045),
 'sony_fl': (-.040,-.025,-.050,.085,.020),
 'sony_in': (.008,-.020,.015,.030,.021),
 'sony_sh': (-.020,-.018,.015,.025,.025),
 'sony_vv2':(-.075,-.070,.060,-.065,.020),
 'canon_portrait':(-.015,-.025,.015,.019,.018),
 'canon_detail':(-.025,-.030,.018,.025,.030),
 'canon_land':(-.060,-.065,.090,-.070,.035),
 'fuji_chrome':(-.025,-.025,-.030,.065,.035),
 'fuji_velvia':(-.085,-.065,.065,-.070,.028),
 'fuji_eterna':(-.015,-.020,.020,.030,.018),
 'fuji_reala':(-.040,-.045,.050,-.030,.025),
 'print400':(-.015,-.055,.022,.035,.030),
}

def smooth(x):
    x=np.clip(x,0.,1.)
    return x*x*(3.-2.*x)

def tone_identity(key,rgb,y,skin,tone,pigment,face=None):
    """Separate material density and print contrast, with neutral anchors."""
    _,dr,dg,dl,db,dc,lower,upper=SIGNATURE[key]
    r,g,b=rgb.transpose(2,0,1)
    hi=rgb.max(2);lo=rgb.min(2);span=hi-lo
    # A luminance contrast across real lower/upper midtones, not HDR or new
    # local light. End slope is nonzero; near-endpoint coloured source
    # retains all recovery room. A second limiter leaves printable tone.
    room=smooth((.977-hi)/.116)*smooth((lo-.008)/.080)
    lit=smooth((y-.05)/.22)*smooth((.95-y)/.20)
    lower_mid=smooth((.60-y)/.43);upper_mid=smooth((y-.31)/.43)
    flesh=smooth((skin-.29)/.60)
    keep=1.-.82*flesh
    if face is not None:keep*=1.-.92*face
    oldroom=smooth((.95-np.maximum(-pigment.min(2)/np.maximum(tone,.003),pigment.max(2)/np.maximum(1.-tone,.003)))/.30)
    curve=(lower*lower_mid+upper*upper_mid)*lit
    red=smooth((r-np.maximum(g,b)-.022)/.19)*smooth((.58-span)/.27)
    gold=smooth((r-g-.017)/.11)*smooth((g-b-.018)/.14)*smooth((y-.27)/.32)
    leaf=smooth((g-r+.025)/.135)*smooth((g-b-.035)/.16)
    blue=smooth((b-g-.012)/.18)*smooth((b-r-.040)/.21)
    cyan=smooth((g-r-.025)/.16)*smooth((b-r-.030)/.21)*smooth((.13-np.abs(g-b))/.11)
    material=(dr*red+dg*gold+dl*leaf+db*blue+dc*cyan)*lit*smooth((span-.045)/.12)*oldroom
    # Curves do not recolour neutral highlights. Apply the density change
    # while the existing one-ray gamut compression still has all headroom.
    paper=smooth((y-.60)/.22)*smooth((.20-span)/.15)
    green_tie=smooth((g-np.maximum(r,b)+.006)/.10)*(1.-smooth(np.abs(r-b)/.145))
    bluegreen_tie=smooth((np.minimum(g,b)-r+.006)/.12)*(1.-smooth(np.abs(g-b)/.145))
    stable=1.-.90*np.maximum(green_tie,bluegreen_tie)
    delta=room*keep*(curve+material)*(1.-.86*paper)*stable
    # Lowering tone of an already deep blue may newly drive the red
    # channel to 0, even if the source itself never clipped. Symmetric
    # margin for the bright channel avoids refilling recovered whites.
    available=np.where(delta<0.,tone+pigment.min(2),1.-tone-pigment.max(2))
    ceiling=smooth((available-.034)/.14)
    # A channel may still be far from black but a negative tone move can
    # visibly increase the relative saturation of a bright blue cloth/sky.
    # Keep the extra density out of such already intensely developed dyes.
    printed_sat=np.ptp(pigment,axis=2)/np.maximum(.001,tone+pigment.max(2))
    ceiling*=np.where(delta<0.,smooth((.84-printed_sat)/.15),1.)
    return tone+delta*ceiling

# Additional current mono printing density, not a fixed black-floor shift.
_MONO={
    'softmono':(-.018,.022,.58),
    'mono':(-.056,.028,.42),
    'hardmono':(-.068,.035,.36),
    'hicontrast':(-.077,.025,.34),
}

def mono_identity(key,source_luma,tone,face=None):
    low, high, pivot=_MONO[key]
    # Hard Mono already has a pronounced dark toe: apply only to printable
    # midtones. Don't darken recorded near-black or a low-key source further.
    lower=smooth((source_luma-.12)/.22)*smooth((pivot+.12-source_luma)/.31)
    upper=smooth((source_luma-pivot)/.30)*smooth((.95-source_luma)/.20)
    room=smooth((tone-.08)/.21)*smooth((.96-tone)/.22)
    delta=room*(low*lower+high*upper)
    # A black-and-white print can hold a deep one-sided key without
    # burying recorded dark structure. The toe remains dark; recover
    # a small part of already-present printable low-side information,
    # rather than lifting all blacks to an artificial matte grey.
    if key in ("hardmono","hicontrast"):
        source_detail=(smooth((source_luma-.10)/.20)*smooth((.46-source_luma)/.24)
                       *smooth((source_luma-tone-.055)/.22))
        delta+=.085*source_detail*np.maximum(0.,source_luma-tone)
    if face is not None:delta*=1.-.88*face
    return tone+delta

# Defects jointly present in a prior accepted look and a stronger new one:
# an already bright, low-colour mountain becomes brighter and brighter,
# or a colourful leaf/purple petal becomes electric. These are not new
# material to enhance. Scope the correction to the signatures that need it.
_DENSE_GUARDS={
    'positive':(.20,.14), 'vivid':(.43,.40), 'alpine':(.49,.37),
    'gr_snap':(.20,.16), 'canon_land':(.68,.46), 'fuji_velvia':(.50,.45),
    'sony_vv2':(.41,.36), 'sony_fl':(.29,.27), 'gr_night':(.13,.18),
    'cross':(.16,.11), 'cinema_green':(.19,.16),
}
_AIR_PRINT={
    'canon_land':(.78,.76), 'alpine':(.67,.64),
    'sony_fl':(.51,.54), 'fuji_velvia':(.58,.61),
    'vivid':(.49,.52), 'sony_vv2':(.51,.53),
}
_PORTRAIT_LIGHT={'portrait':.86, 'canon_portrait':.74,'sony_sh':.45,'fuji_reala':.49}

def recorded_blue_anchor(source):
    """Strength of a genuinely coloured blue source, not pale cyan air.

    Require separations between B and G/R, plus both absolute dye range
    and source relative saturation. This is a continuous pigmented-material
    condition, not a detected sky, location or photographed example.
    """
    r,g,b=source.transpose(2,0,1)
    span=source.max(2)-source.min(2)
    sat=span/np.maximum(.001,source.max(2))
    return (smooth((b-g-.035)/.12)*smooth((b-r-.16)/.23)
            *smooth((sat-.55)/.24)*smooth((span-.30)/.27))

def material_recovery(key,source,developed,source_luma,skin,face=None):
    """Protect a few source material anchors without wiping out the grade.
    Keys differ deliberately. It never labels a stone, sky or face from the
    file identity. Same fixed luma/chromaticity response is used in current
    LUT and spatial paths; actual facial geometry only helps portraits.
    """
    guard=_DENSE_GUARDS.get(key)
    light_amount=_PORTRAIT_LIGHT.get(key)
    if guard is None and light_amount is None:return developed
    a=source;out=developed
    dst_y=.213*out[...,0]+.715*out[...,1]+.072*out[...,2]
    y=source_luma
    sr=a.max(2)-a.min(2);dr=out.max(2)-out.min(2)
    if guard is not None:
        light,paint=guard
        # Retain the existing light falloff on an already bright neutral
        # or muted rock/grass/sky. Only correct added excess lift; no local
        # contrast boost or per-image relighting.
        source_sat=sr/np.maximum(.001,a.max(2))
        # Ordinary healthy, middle-valued green material is not pale
        # atmospheric haze. Use absolute and relative source colour so
        # the stronger landscape profile keeps its own contrast.
        muted=smooth((.225-sr)/.16)*smooth((.325-source_sat)/.16)
        bright=smooth((y-.48)/.30)
        lift=np.maximum(0.,dst_y-y)
        delta_l=light*muted*bright*smooth((lift-.028)/.095)*lift
        # Low-colour mountain/walls can become too colourful from earlier
        # stacked print curves. Pull only the added chromatic spread
        # towards the material's source illuminant. Keep genuine hues.
        coloured_excess=smooth((dr-sr-.012)/.075)
        mix=paint*.88*muted*coloured_excess*(.45+.55*bright)
        current=out-dst_y[...,None]
        original=a-y[...,None]
        chroma=current+mix[...,None]*(original-current)
        ss=sr/np.maximum(.001,a.max(2));ds=dr/np.maximum(.001,out.max(2))
        rgb=a.transpose(2,0,1)
        if key in _AIR_PRINT:
            # Near-distant atmosphere is recorded as low-to-medium
            # chroma blue/cyan, not a saturated blue foreground object.
            # An extra luminous cyan wash destroys the natural layered
            # mountain/sky/terrain aerial perspective. Use source colour
            # and original illumination only, not an image category.
            air_light,air_colour=_AIR_PRINT[key]
            r,g,b=rgb
            air=smooth((np.minimum(g,b)-r-.008)/.075)
            air*=smooth((.52-ss)/.33)*smooth((y-.24)/.34)*(1.-.93*skin)
            if face is not None:air*=1.-face
            # The expanded dye, not the existence of cyan, triggers
            # recovery. A sky/rock with no shift remains neutral.
            dye_shift=smooth((np.ptp(current-original,axis=2)-.012)/.085)
            air_mix=.86*air_colour*air*dye_shift
            chroma+=air_mix[...,None]*(original-chroma)
            air_lift=air_light*air*smooth((lift-.012)/.08)*lift
            delta_l=np.maximum(delta_l,air_lift)
            # Bright yellow-green vegetation may have a clear source
            # separation from nearby dark trees already. Do not create
            # a neon patch or add a second 'HDR' contrast on slopes.
            sunny=(smooth((g-b-.025)/.145)*smooth((g-r+.055)/.13)
                   *smooth((y-.495)/.24)*(1.-.93*skin))
            if face is not None:sunny*=1.-face
            grass_lift=.66*air_light*sunny*smooth((lift-.012)/.08)*lift
            delta_l=np.maximum(delta_l,grass_lift)
            grass_mix=.47*air_colour*sunny*dye_shift*smooth((dr-sr-.015)/.11)
            chroma+=grass_mix[...,None]*(original-chroma)
        green=smooth((rgb[1]-np.minimum(rgb[0],rgb[2])-.025)/.18)*smooth((rgb[1]-rgb[0]+.05)/.12)
        violet=smooth((np.minimum(rgb[0],rgb[2])-rgb[1]-.010)/.14)
        blue=smooth((rgb[2]-rgb[0]-.025)/.20)*smooth((rgb[2]-rgb[1]+.012)/.16)
        pigment=np.maximum(np.maximum(green,violet),blue)
        # Pale violet and lit purple are distinct from already saturated
        # purple dye. Keep flower/fabric pastel tonal structure rather
        # than doubling a modest delicate tint into neon pink.
        pastel=violet*smooth((y-.35)/.30)*smooth((.64-ss)/.25)
        pastel*=smooth((ds-ss-.020)/.14)
        chroma+=(.63*paint*pastel*(1.-.85*skin))[...,None]*(original-chroma)
        paint_risk=smooth((ss-.46)/.34)*smooth((ds-.68)/.23)*smooth((ds-ss-.012)/.115)
        # Saturation growth in an authentic deep blue sky/textile/water
        # is not the same as an invented cyan in a low-colour distant
        # mountain or a neon yellow-green leaf. Excess restoration was
        # whitening and darkening such a blue ray perceptually even
        # at constant display luminance. Retain the stock's true-blue
        # identity while the existing endpoint/gamut guards still run.
        if key in _AIR_PRINT:
            paint_risk*=1.-.97*recorded_blue_anchor(source)
        # Refrain from adding electric density to already chromatic source
        # leaf/fabric/petal/ice. Equal-luminance chroma scaling preserves hue.
        chroma*=(1.-paint*paint_risk*(.25+.75*pigment)*(1.-.70*skin))[...,None]
        out=(dst_y-delta_l)[...,None]+chroma
        dst_y=dst_y-delta_l
    if key=="canon_portrait":
        # Portrait rendering deliberately lets background foliage recede
        # behind the person, rather than asking Canon Land to over-ink
        # an already vivid green in order to maintain brand separation.
        # This only returns a little of the added environmental dye to
        # the source colour and never rewrites the subject's complexion.
        red,green,blue=source.transpose(2,0,1)
        leaf=smooth((green-red-.005)/.08)*smooth((green-blue-.020)/.11)*(1.-.95*skin)
        if face is not None:leaf*=1.-face
        current=out-dst_y[...,None];original=source-y[...,None]
        excess=smooth((np.ptp(current,axis=2)-sr-.010)/.055)
        out=out+(.19*leaf*excess)[...,None]*(original-current)
    if light_amount is not None:
        # Do not brighten pale complexions independently of their actual
        # scene. Mildly restrain only new positive lift in already lit
        # source skin; dark profiles and recorded colour are untouched.
        pale=smooth((y-.40)/.22)*smooth((.31-sr)/.20)*skin
        if face is not None:pale*=.26+.74*face
        else:pale*=.26
        added=np.maximum(0.,dst_y-y)
        out=out-(light_amount*pale*smooth((added-.003)/.032)*added)[...,None]
    # An input channel may already be at 0/255 although the prior print
    # recovered a nearby code. Returning a colour ray toward the source
    # must not fill that regained headroom. Fade the added recovery
    # continuously only when BOTH the source and the existing developed
    # corresponding channel are near the same end. No RGB hard clamp.
    src_hi=smooth((a-.945)/.043);dst_hi=smooth((developed-.945)/.047)
    src_lo=smooth((.055-a)/.043);dst_lo=smooth((.055-developed)/.047)
    endpoint=np.maximum(src_hi*dst_hi,src_lo*dst_lo).max(2)
    return developed+(1.-endpoint[...,None])*(out-developed)
