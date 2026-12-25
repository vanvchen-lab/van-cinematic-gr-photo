"""Colour-stock dye separation in the current sRGB print path (not a new mode).

The stock chooses how ambiguous mid-chroma material is separated, not how
much every pixel is saturated. A colour-only, equal-luma stage: never lift a
shadow, paint a white highlight or sharpen a boundary. No image statistics or
detector are required by the static transform. True face context, if supplied
by the spatial pipeline, only reduces the correction. Printed dyes are passed
to the existing rich-v3 dye/gamut limits, not applied on top of them.
"""
import numpy as np
from stock_response import lab

# Stock values: body, sunlit gold, blue/cyan, olive-to-leaf, red, hue separation.
# They are fractional *peak* mid-pigment responses, not whole-image gains.
# Quiet stocks get selective separation rather than borrowing a vivid stock.
DYES = {
    "positive":      (.23,.26,.27,.17,.29,.84),
    "negative":      (.17,.19,.20,.17,.18,.68),
    "bleach":        (.05,.12,.14,.06,.13,.43),
    "golden":        (.13,.36,.12,.13,.16,.94),
    "bluehour":      (.15,.22,.32,.10,.20,.87),
    "neon":          (.11,.12,.24,.09,.27,.65),
    "portrait":      (.13,.22,.23,.13,.12,.73),
    "alpine":        (.12,.21,.26,.09,.17,.84),
    "window":        (.13,.29,.21,.14,.12,.89),
    "cross":         (.18,.21,.30,.21,.24,.84),
    "retro":         (.10,.29,.15,.14,.13,.82),
    "flash":         (.15,.15,.20,.13,.27,.65),
    "vivid":         (.25,.33,.24,.17,.31,.85),
    "hdrtone":       (.14,.16,.23,.18,.17,.62),
    "cinema_yellow": (.12,.31,.15,.15,.16,.98),
    "cinema_green":  (.13,.16,.18,.30,.16,.93),
    "gr_snap":       (.23,.21,.28,.21,.26,.73),
    "gr_mist":       (.08,.16,.15,.12,.13,.47),
    "gr_night":      (.11,.23,.29,.11,.23,.85),
    "sony_fl":       (.11,.25,.28,.20,.11,.81),
    "sony_in":       (.045,.23,.11,-.020,.15,.51),
    "sony_sh":       (.12,.28,.19,.17,.16,.58),
    "sony_vv2":      (.22,.36,.23,.15,.32,.87),
    # Canon Portrait lets green surroundings recede from the skin without
    # desaturating them; a negative leaf offset spends less of its body gain.
    "canon_portrait":(.09,.16,.19,-.075,.12,.59),
    "canon_detail":  (.16,.18,.20,.18,.18,.66),
    "canon_land":    (.18,.26,.30,.24,.19,.89),
    "fuji_chrome":   (.065,.15,.19,.10,.17,.65),
    "fuji_velvia":   (.22,.32,.27,.15,.29,.94),
    "fuji_eterna":   (.05,.18,.18,.09,.12,.48),
    "fuji_reala":    (.12,.22,.22,.13,.20,.65),
    "print400":      (.12,.22,.17,.15,.19,.64),
}

def _smooth(x):
    v=np.clip(x,0.,1.)
    return v*v*(3.-2.*v)

def _arc(h, center, radius):
    # Circular triangular sector with smooth joins at centre and both ends.
    d=np.abs(h-center)
    return _smooth(1.-np.minimum(d,6.-d)/radius)

def separate_dyes(key, rgb, y, skin, tone, pigment, rich, face=None, *, return_room=False):
    """Return centred sRGB dye vector. Frozen/legacy paths never call this."""
    body, gold, sky, leaf, red, turn = DYES[key]
    r,g,b=rgb.transpose(2,0,1)
    hi=np.maximum(np.maximum(r,g),b)
    lo=np.minimum(np.minimum(r,g),b)
    span=hi-lo
    safe=np.maximum(span,1.e-6)
    # Hue in sextants [0,6). Stable tie handling, no per-tile reductions.
    angle=np.where(hi==r, (g-b)/safe,
                   np.where(hi==g,2.+(b-r)/safe,4.+(r-g)/safe))
    angle=np.where(angle<0.,angle+6.,angle)
    amber=_arc(angle,.70,.72)*_smooth((y-.20)/.37)  # yellow gold needs real light
    blue=_arc(angle,3.56,1.04)
    green=_arc(angle,1.75,1.02)
    crimson=_arc(angle,5.95,.65)
    # Known endpoints, neutral stock casts, and already dense source colours
    # must not accumulate more dye. Use a second, *developed* reserve so a
    # subdued source pushed by an upstream look cannot clip on this pass.
    gate=_smooth((span-.020)/.12)*_smooth((.87-span)/.35)
    gate*=_smooth((y-.035)/.145)*_smooth((.975-y)/.16)
    # A pale cyan sky can already have B=255 even though its luma and
    # relative saturation look moderate. Do not refill a channel that
    # the existing grade recovered. Symmetric for a channel near zero.
    source_room=_smooth((.970-hi)/.170)*_smooth((lo-.014)/.071)
    gate*=source_room
    density=np.ptp(pigment,axis=2)
    gate*=_smooth((.83-density)/.38)
    # Do not turn a 78%-saturated blue dye into 90% merely because its
    # brightest channel is still a midtone. A test for gamut headroom
    # alone misses deep electric water/sky/fabric in the ordinary print.
    printed_sat=density/np.maximum(.001,tone+pigment.max(2))
    print_room=_smooth((.84-printed_sat)/.22)
    # In R+ this is an upstream latent dye, not the displayed saturation:
    # the existing terminal palette guard compresses it a second time.
    # Preserve the strong vs muted brand separation before that guard;
    # source channel and true gamut endpoint reserves are unchanged.
    gate*=(.55+.45*print_room) if rich else print_room
    # A dark, pure blue can have modest absolute span but already be intense.
    # A relative-saturation shoulder protects it just like a bright sign.
    saturation=span/np.maximum(hi,.001)
    gate*=_smooth((.84-saturation)/.24)
    # Give previously subdued pigment more latitude than a look whose existing
    # print already expands the same source material by 45--100 percent.
    prior=density/np.maximum(.09,span)
    gate*=1.-.42*_smooth((prior-1.45)/.60)
    # Shade lit by a blue sky is not the sky itself (snow/stone included).
    # No hard semantic label: a dark blue object simply spends less dye.
    retreat=.35 if key in ("bluehour","gr_night","neon") else .74
    gate*=1.-retreat*blue*_smooth((.47-y)/.27)
    # A low-colour warm material can have a slight pre-existing green
    # print cast. Don't deepen a green cast the source doesn't support.
    og=_smooth((.21-span)/.115)*_smooth((r-g+.009)/.04)*_smooth((g-b+.012)/.05)
    gate*=1.-.91*og*_smooth((pigment[...,1]-pigment[...,0]+.016)/.050)
    # RGB span by itself mistakes a beige cabin shell for a fully inked
    # subject. Gate the developed pigments on genuine perceptual chroma.
    # Expand mid-pigment that the stock previously suppressed, rather than
    # applying a wash to quiet warm-grey surroundings.
    _,op_a,op_b=lab(rgb)
    source_c=np.sqrt(op_a*op_a+op_b*op_b)
    # Real amber/yellow sits further toward +b than a common red-orange
    # complexion. Use a curved, feathered OKLab window: grey beige and
    # already saturated signage are not eligible. No skin/wood filename
    # or any inferred picture category participates in this decision.
    direction=(.1391731*op_a+.9902681*op_b)/np.maximum(.001,source_c)
    amber_field=(_smooth((direction-.949)/.038)
                 *_smooth((source_c-.040)/.033)*_smooth((.205-source_c)/.055)
                 *_smooth((y-.25)/.23)*_smooth((.90-y)/.15))
    # Preserve a credible face even under a yellow practical.
    if face is not None:
        amber_field*=1.-face
    gate*=.035+.965*_smooth((source_c-.025)/.055)
    gate*=1.+.30*_smooth((1.20-prior)/.55)
    # Soft curve based on actual channel headroom (not a hard RGB clamp).
    usage=np.maximum(-pigment.min(2)/np.maximum(.001,tone),
                      pigment.max(2)/np.maximum(.001,1.-tone))
    gate*=_smooth((.95-usage)/.30)
    # A skin-coloured wall is not a face. Keep a modest spectral precaution
    # for unboxed/distant skin and a stronger gate only on known face ovals.
    locus=skin*_arc(angle,.49,.54)
    gate*=1.-.58*locus*(1.-.68*amber_field)
    # A narrow, fully credible complexion core is an anchor even without
    # detector geometry (including small faces). It ends before sunlit
    # yellow/gold. Surrounding warm paint still has a continuous response.
    core=(_smooth((skin-.82)/.14)*_smooth((angle-.10)/.20)
          *_smooth((.79-angle)/.20)*_smooth((.58-saturation)/.13))
    gate*=1.-core*(1.-.80*amber_field)
    if face is not None:
        gate*=1.-.92*face
    # Both modes use the same stock; R+ introduces dye gently upstream of
    # the existing rich-v3 soft shoulder. Near-grey midtones remain neutral.
    extra=(_smooth((y-.15)/.14)*_smooth((.90-y)/.17)
           *_smooth((span-.04)/.11)*_smooth((.72-span)/.28)*(1.-skin*(1.-.72*amber_field)))
    # Ordinary remains the first print; R+ spends the extra dye budget.
    # Shared neutral, flesh, deep colour and paper anchors cannot diverge.
    # If the ordinary print already produces 1.4x the input dye, spend
    # less there instead of letting ordinary overtake R+ in strong stocks.
    plain=.48*(.17+.83*_smooth((1.40-prior)/.38))
    level=plain+1.48*extra if rich else plain
    weight=body+gold*(amber+.30*amber_field)+sky*blue+leaf*green+red*crimson
    result=pigment*(1.+level*gate*weight)[...,None]
    # Very small, luminance-orthogonal hue separations: sunlit amber away
    # from yellow; blue away from turquoise; deep leaf cooler, lit olive
    # warmer. Protect native cyan cloth/water by attenuating the blue turn
    # unless the source actually separated B from G. No spatial sky claim.
    daylight=_smooth((y-.30)/.36)
    warm=amber*gold*(.7+.3*daylight)
    clear=blue*sky*_smooth((b-g+.006)/.115)
    leaves=green*max(0.,leaf)*((daylight-.46)*.67 + (.25-_smooth((angle-1.35)/.9))*.34)
    scarlet=crimson*red
    # In/out hue changes have bounded magnitude: peak shift is a small
    # fraction of *developed* dye, not a colour overlay on achromatic pixels.
    t=level*gate*np.minimum(span,density)*turn*.19
    dr=t*(1.32*warm-.42*clear+.96*leaves+.18*scarlet)
    dg=t*(.02*warm-.29*clear-.28*leaves-.18*scarlet)
    db=t*(-1.08*warm+.97*clear-.61*leaves-.12*scarlet)
    dy=.213*dr+.715*dg+.072*db
    result[...,0]+=dr-dy
    result[...,1]+=dg-dy
    result[...,2]+=db-dy
    if return_room:
        # Only the allowance before the original rich soft knee can grow.
        # Once the source or developed stock runs low on usable channel
        # room, this is *identically zero*, retaining the old dense-dye cap.
        room=(.33*(.60+.45*gold/.32)*amber_field*source_room*print_room
              *_smooth((.69-saturation)/.22)*_smooth((.68-density)/.21)
              *_smooth((.93-usage)/.34))
        return result,room
    return result
