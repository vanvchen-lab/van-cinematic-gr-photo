#!/usr/bin/env python3
"""van cinematic + Ricoh GR photo framing/grading.

Deterministic grade + letterbox measured from van's 20 reference photos:
  xpan      content 2.66:1, bars each ~5.5% landscape or 16.6% phone
  univisium content 2:1,    charcoal matte border ~5.5% on a 2:1 canvas
Outpaint mode writes a canvas + mask (white = generate) + prompt file.
Requires Pillow + numpy.
"""
import argparse, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter, ImageOps

FORMATS = {
    # content_ratio, bar fraction of canvas height (landscape view), matte
    "xpan": dict(ratio=2.66, bar=0.166, matte=False),
    "univisium": dict(ratio=2.0, bar=0.055, matte=True),
}
RECIPES = {
    # exposure EV, saturation, contrast S strength, shadow teal, highlight warm, grain
    "positive": dict(ev=-0.79, sat=1.17, s=0.65, teal=0.84, warm=0.77, grain=0.43, mid=0.15, halation=0.35),
    "negative": dict(ev=-0.52, sat=0.82, s=0.40, teal=0.28, warm=0.85, grain=0.48, mid=0.45, halation=0.25),
    "bleach": dict(ev=-1.04, sat=0.66, s=0.99, teal=0.54, warm=0.78, grain=0.59, mid=0.0, halation=0.8),
    "golden": dict(ev=-0.69, sat=1.09, s=0.62, teal=0.70, warm=1.23, grain=0.43, mid=0.5, halation=0.6),
    "bluehour": dict(ev=-0.55, sat=1.01, s=0.54, teal=1.13, warm=0.76, grain=0.48, mid=0.1, halation=0.5),
    "neon": dict(ev=-0.69, sat=1.11, s=0.70, teal=0.98, warm=0.93, grain=0.61, mid=0.2, halation=1.0),
    "portrait": dict(ev=-0.42, sat=0.95, s=0.38, teal=0.44, warm=0.74, grain=0.39, mid=0.4, halation=0.3),
    "alpine": dict(ev=-0.48, sat=1.03, s=0.47, teal=0.48, warm=0.65, grain=0.41, mid=0.2, halation=0.25),
    "window": dict(ev=-0.72, sat=0.87, s=0.73, teal=0.37, warm=0.57, grain=0.46, mid=0.1, halation=0.3),
    # GR in-camera family added 2026-12-20: monochrome x2, cross process,
    # retro, direct-flash. tk = tone key (highlight/shadow pivot shift).
    "mono": dict(ev=-0.35, sat=0.0, s=0.55, teal=0.0, warm=0.0, grain=0.55, mid=0.0, halation=0.2, tk=0.0),
    "hardmono": dict(ev=-0.75, sat=0.0, s=1.05, teal=0.0, warm=0.0, grain=0.65, mid=0.0, halation=0.35, tk=-0.06),
    "cross": dict(ev=-0.45, sat=1.05, s=0.75, teal=0.9, warm=0.35, grain=0.5, mid=0.0, halation=0.4, tk=0.03),
    "retro": dict(ev=-0.25, sat=0.72, s=0.32, teal=0.25, warm=0.95, grain=0.6, mid=0.55, halation=0.3, tk=0.08),
    "flash": dict(ev=-0.55, sat=1.02, s=0.7, teal=0.45, warm=0.6, grain=0.45, mid=0.15, halation=0.7, tk=-0.04),
}

def strip_bars(im, thresh=22):
    a = np.asarray(im).max(axis=2)
    dark = a <= thresh
    rows = np.where(dark.mean(axis=1) < 0.98)[0]
    cols = np.where(dark.mean(axis=0) < 0.98)[0]
    if len(rows) == 0 or len(cols) == 0:
        return im
    return im.crop((int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1))

def crop_to_ratio(im, ratio, focal_y=0.5, focal_x=0.5):
    w, h = im.size
    cur = w / h
    if cur > ratio:
        nw = int(h * ratio); x = int((w - nw) * focal_x)
        return im.crop((x, 0, x + nw, h))
    nh = int(w / ratio); y = int((h - nh) * focal_y)
    return im.crop((0, y, w, y + nh))

def grade(im, recipe, strength=1.0, grain_scale=1.0, seed=7, vignette=1.0, spatial=True, hdf=0.0, drc=0.0, clarity=0.0):
    r = RECIPES[recipe]
    w, h = im.size
    src = np.asarray(im)
    light = np.asarray(im.convert("L"))
    # Blur only the highlight mask, never the detail layer.
    glow = Image.fromarray(np.maximum(light, 180) - 180)
    halo = np.asarray(glow.filter(ImageFilter.GaussianBlur(max(2, w / 180))))
    # Halation: strong highlights bleed a red-orange fringe (film base reflection).
    hot = Image.fromarray(np.maximum(light, 205) - 205)
    halation = np.asarray(hot.filter(ImageFilter.GaussianBlur(max(3, w / 110))))
    dark = np.clip((110 - np.median(light[::8, ::8])) / 85, 0, 1)
    rng = np.random.default_rng(seed)
    result = np.empty_like(src)
    x2 = np.linspace(-1, 1, w, dtype=np.float32)**2
    y2 = np.linspace(-1, 1, h, dtype=np.float32)**2
    unit = lambda z: np.clip(z, 0, 1)
    dusk = recipe in ("bluehour", "golden")
    if dusk or recipe == "positive":
        guide = np.asarray(im.filter(ImageFilter.GaussianBlur(max(2, w/160))))
        height = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    for start in range(0, h, 192):
        rows = slice(start, start + 192)
        a = src[rows].astype(np.float32) / 255
        red, green, blue = a.transpose(2, 0, 1)
        l = .213*red + .715*green + .072*blue
        skin = unit((red-green)*14)*unit((green-blue)*20)*unit((.42-red+green)*8)
        # Shadowed skin has small absolute RGB differences.
        skin = np.maximum(skin, unit((red-green+.004)*56)*unit((red-blue)*31)
                          *unit((.34-l)*8)*unit((.22-red+green)*10))
        olive = unit((green-blue)*10)*unit((green-red+.045)*10)
        cool = unit((blue-red)*7)*unit((blue-green+.04)*9)
        accent = unit((red-np.maximum(green, blue))*6)
        neutral = unit(1-(a.max(2)-a.min(2))/.18)
        white = neutral*unit((l-.61)/.26)
        if recipe == "alpine":
            olive *= .34
            cool *= .58
        # Preserve shadow steps on already dark inputs and reserve white headroom.
        depth = (1-.68*dark)*(1-.72*skin)
        tone = l * (1 + (2**(r["ev"]/2.2)-1)*depth*(1-l*l))
        # Sigmoid tone mapping (darktable filmic/sigmoid inspired): compress
        # luminance only, hue preserved by chroma scaling below; soft toe/shoulder.
        sig = 1/(1+np.exp(-(l-.52)*(2.2+3.4*r["s"])))
        sig = (sig-1/(1+np.exp(.52*(2.2+3.4*r["s"]))))/(1/(1+np.exp(-.48*(2.2+3.4*r["s"])))-1/(1+np.exp(.52*(2.2+3.4*r["s"]))))
        tone += depth*(.45*r["s"]*l*(1-l)*(l-.52) + .55*(np.clip(sig,0,1)-l)*r["s"])
        tone *= 1-.13*olive-.07*cool
        tone = np.clip(tone + r.get("tk",0)*(1-np.abs(l-.5)*2), 0, 1)
        sat = r["sat"] + .35*accent + .32*cool - .46*olive
        sat += (1-sat)*skin*.88
        if recipe in ("mono","hardmono"):
            sat = sat*0
        shadow = unit((.63-l)/.42)*unit(l/.16)*r["teal"]*(1-.92*skin)
        gold = unit((l-.27)/.46)*unit((1-l)/.21)*r["warm"]*(1-.73*skin)*(1-.88*cool)
        gold *= 1-.85*white
        if recipe == "alpine":
            tone += .54*white*(l-tone)
            shadow *= 1-.65*neutral
        elif recipe == "window":
            # Keep the surround dense while easing compression in the view.
            view = unit((l-.18)/.44)
            tone += .68*view*(l-tone)
            shadow *= view
            sat += .6*(1-sat)*neutral
        elif recipe == "negative":
            shadow *= 1-.65*neutral
            gold *= 1-.65*neutral
            # Negative-film hue base (not just desaturation): reds retreat
            # from solid-bright to faded vermilion (darker, less blue/purple,
            # a touch of orange), greens turn from yellow toward blue.
            # Skin is excluded so faces keep their colour.
            neg_red = accent*(1-skin)
            # Only genuinely green, reasonably saturated pixels turn blue;
            # pale cream/yellow walls must not go cyan.
            neg_green = (olive*(1-skin)*unit((green-np.maximum(red, blue))*9)
                         *unit(((a.max(2)-a.min(2))-.06)*7))
            tone *= 1-.09*neg_red
            sat -= .22*neg_red + .05*neg_green
        elif recipe == "neon":
            sat += .65*(1-sat)*unit((a.max(2)-.72)/.26)
        elif recipe == "portrait":
            tone += .34*skin*(l-tone)
        # Neutral black fabric and lettering have little headroom for teal.
        if recipe != "bleach":
            detail = unit((.23-l)/.17)
            shadow *= 1-.72*detail
            tone += .42*detail*np.maximum(l-tone, 0)
        if recipe == "bleach":
            # Preserve lit cloud edges, including the original cool side.
            pale = unit((l-.32)/.2)*unit((red-blue+.12)/.12)
            shadow *= 1-pale
            gold *= 1-.8*cool
        if recipe == "positive":
            rr, gg, bb = (guide[rows].astype(np.float32)/255).transpose(2, 0, 1)
            daylight = (unit((.70-height[rows])/.6)*unit((bb-gg)/.12)
                        *unit((gg-rr)/.12)*cool*unit((l-.19)/.16))
            tone *= 1-.09*daylight
            shadow *= 1-.85*daylight
            gold *= 1-daylight
        if dusk:
            y = height[rows]
            # Include muted cyan skies, fading out before peach clouds.
            upper = unit((.57-y)/.48)
            rr, gg, bb = (guide[rows].astype(np.float32)/255).transpose(2, 0, 1)
            sky = (upper * unit((bb-rr+.12)/.12) * unit((bb-gg+.135)/.09)
                   * unit((gg-rr+.025)/.048) * unit((l-.18)/.18)
                   * unit((.96-l)/.2) * (1-skin))
            sky *= .78 if recipe == "bluehour" else .25
            warm = unit((red-blue)*12) * unit((green-blue)*20)
            sunset = warm * unit((.8-y)/.18) * unit((l-.45)/.23)
            sat += .14*sunset*(1-.88*skin)
            # Keep reflected amber on pavement and taper teal on neutral asphalt.
            road = unit((y-.64)/.19) * unit((red-blue+.045)/.065)
            shadow *= (1-warm)*(1-.78*road)*(1-sky)
            gold *= 1-sky
            tone *= 1-.13*sky
        chroma = (a-l[..., None])*sat[..., None]
        def tint(mask, rgb):
            return mask[..., None]*np.asarray(rgb, dtype=np.float32)
        chroma += tint(shadow, (-.092,.018,.088)) + tint(gold, (.119,.038,-.104))
        mid_mask = unit(1-np.abs(l-.48)/.34)*(1-.8*skin)*(1-.7*cool)
        if recipe not in ("mono","hardmono"):
            chroma += tint(mid_mask*r.get("mid",0), (.052,.016,-.046))
        if recipe == "negative":
            # Greens go blue-leaning instead of olive; reds shift vermilion.
            chroma += tint(olive*(1-neg_green), (.075,-.012,-.054))
            chroma += tint(neg_green, (-.034,.008,.042))
            chroma += tint(neg_red, (-.018,.038,-.048))
            # Warm brown negative base (reference: stone street, faded warm
            # shadows, bright sky): shadows/mids lean brown, not teal-blue.
            # Cool glass/sky keeps some blue via the cool mask taper.
            brown = unit((.72-l)/.55)*unit(l/.10)*(1-.75*cool)*(1-.6*skin)
            chroma += tint(brown, (.058,.026,-.052))
        elif recipe == "cross":
            # Cross process: shadows go green-cyan, highlights yellow.
            chroma += tint(unit((.6-l)/.5), (-.05,.075,.045))
            chroma += tint(unit((l-.55)/.4), (.07,.045,-.09))
            chroma += tint(olive, (-.03,.05,.02))
        elif recipe == "retro":
            # Retro: faded warm wash, lifted milky shadows.
            chroma += tint(unit((.75-l)/.6), (.045,.02,-.04))
            chroma += tint(olive, (.06,-.01,-.045))
        elif recipe in ("mono","hardmono"):
            pass  # true monochrome: no colour tints at all
        elif recipe == "flash":
            # Direct flash: foreground pops, edges fall to black (vignette
            # handled spatially); keep skin/white foreground clean.
            chroma += tint(olive, (.075,-.012,-.054))
        else:
            chroma += tint(olive, (.075,-.012,-.054))
        if dusk:
            chroma += tint(sky, (-.16,-.014,.145))
        # Scale all channels together at gamut boundaries to preserve hue.
        scale = np.minimum(1, np.minimum(tone/np.maximum(.001,-chroma.min(2)),
                                        (1-tone)/np.maximum(.001,chroma.max(2))))
        color = tone[..., None] + chroma*scale[..., None]
        if spatial and recipe not in ("mono","hardmono"):
            color += tint(halo[rows]/np.float32(75), (.095,.069,.044))*(1-color)
            color += tint(halation[rows]/np.float32(50)*r.get("halation",0)*.16, (.30,.055,.012))*(1-color)
        edge = ((x2+y2[rows,None])*.5)**2
        protection = np.maximum(skin, unit((.32-l)/.24))
        if spatial:
            color *= (1-(.42 if recipe=="flash" else .21)*vignette*edge*(1-.75*protection))[...,None]
        color = a + strength*(color-a)
        noise = rng.standard_normal(l.shape).astype(np.float32)
        amp = .023*r["grain"]*grain_scale*(.30+2.1*l*(1-l)+.55*(1-l)**2)
        color += (noise*amp)[...,None]
        if recipe not in ("mono","hardmono"):
            color += rng.standard_normal((*l.shape,3)).astype(np.float32)*(amp*.14)[...,None]
        result[rows] = np.rint(unit(color)*255).astype(np.uint8)
    out = Image.fromarray(result)
    if spatial and (hdf or drc or clarity):
        arr = np.asarray(out).astype(np.float32)/255
        lum = arr @ np.array([.213,.715,.072],dtype=np.float32)
        if drc:
            # GR dynamic-range compensation: adaptive highlight roll-off +
            # shadow lift, scaled by measured clipping in the source.
            hi = float((light>242).mean()); lo = float((light<12).mean())
            k = drc*min(1.0, (hi+lo)*6+.25)
            arr = arr*(1-k*.35*np.clip((lum-.6)/.4,0,1)[...,None])
            arr = arr + k*.16*np.clip((.35-lum)/.35,0,1)[...,None]*(1-arr)
        if clarity:
            # Mid-frequency contrast (GR clarity), no sharpening halos:
            # detail = image - wide blur, weighted to midtones.
            blur = np.asarray(out.filter(ImageFilter.GaussianBlur(max(3,w/90)))).astype(np.float32)/255
            midw = np.clip(1-np.abs(lum-.5)*2,0,1)[...,None]
            arr = arr + clarity*.55*(arr-blur)*midw
        out = Image.fromarray(np.rint(np.clip(arr,0,1)*255).astype(np.uint8))
        if hdf:
            # GR HDF highlight diffusion: white soft glow from highlights.
            hl = Image.fromarray(np.maximum(np.asarray(out.convert("L")),150)-150)
            glow = np.asarray(hl.filter(ImageFilter.GaussianBlur(max(4,w/60)))).astype(np.float32)/105
            arr = np.asarray(out).astype(np.float32)/255
            arr = 1-(1-arr)*(1-np.clip(glow*hdf*.55,0,1)[...,None])
            out = Image.fromarray(np.rint(np.clip(arr,0,1)*255).astype(np.uint8))
    return out

def letterbox(content, fmt, bar_scale=1.0):
    f = FORMATS[fmt]; w, h = content.size
    if f["matte"]:
        # 2:1 canvas, border ~5.5% each side; content ratio already 2:1
        bw = round(w * 0.055 / 0.89); bh = round(h * 0.055 / 0.89)  # border = 5.5% of canvas
        canvas = Image.new("RGB", (w + 2 * bw, h + 2 * bh), (14, 14, 14))
        canvas.paste(content, (bw, bh)); return canvas
    # bars each 16.6% of canvas height -> bar = 0.166/(1-2*0.166) * content_h
    bar = round(h * f["bar"] / (1 - 2 * f["bar"]) * bar_scale)
    canvas = Image.new("RGB", (w, h + 2 * bar), (0, 0, 0))
    canvas.paste(content, (0, bar)); return canvas

def straighten(im, tilt):
    """Rotate by tilt degrees (PIL CCW positive) and crop inscribed rect.
    Auto tilt estimation was tested and rejected: gradient/projection
    methods were unreliable on real photos (synthetic ok, photos off by
    degrees), so the angle is judged visually by the operator."""
    if not tilt:
        return im, 0.0
    rot = im.rotate(tilt, resample=Image.BICUBIC, expand=False)
    import math
    w,h = im.size; t = math.radians(abs(tilt))
    cw = max(10,int(w*math.cos(t)-h*math.sin(t)))
    ch = max(10,int(h*math.cos(t)-w*math.sin(t)))
    x=(w-cw)//2; y=(h-ch)//2
    return rot.crop((x,y,x+cw,y+ch)), tilt

def preview_sheet(im, ratio, focal_y, focal_x):
    from PIL import ImageDraw, ImageFont
    ZH = {"positive":"正片","negative":"负片","bleach":"漂白","golden":"黄金时刻",
          "bluehour":"蓝调时刻","neon":"霓虹夜景","portrait":"人像","alpine":"高山晴日",
          "window":"窗框式","mono":"柔和黑白","hardmono":"硬黑白","cross":"正负逆冲",
          "retro":"复古","flash":"闪光直打"}
    try:
        font = ImageFont.truetype("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc", 17)
    except Exception:
        font = None
    base = crop_to_ratio(im, ratio, focal_y, focal_x)
    thumb_w = 440; thumb_h = round(thumb_w/ratio)
    small = base.resize((thumb_w, thumb_h), Image.LANCZOS)
    names = list(RECIPES)
    cols = 2; rows = (len(names)+1)//2
    sheet = Image.new("RGB",(cols*thumb_w, rows*(thumb_h+26)),(18,18,18))
    d = ImageDraw.Draw(sheet)
    for i,name in enumerate(names):
        g = grade(small, name, strength=1.0)
        x=(i%cols)*thumb_w; y=(i//cols)*(thumb_h+26)
        sheet.paste(g,(x,y+26)); d.text((x+8,y+5),f"{name} {ZH.get(name,'')}",fill=(240,240,240),font=font)
    return sheet

def composition_grid(im, kind="thirds"):
    """Overlay composition grid (thirds/golden/diagonal) for checking framing."""
    from PIL import ImageDraw
    out = im.convert("RGB").copy(); d = ImageDraw.Draw(out)
    w, h = out.size; col = (255, 80, 80)
    fr = [1/3, 2/3] if kind == "thirds" else [0.382, 0.618]
    if kind in ("thirds", "golden"):
        for f in fr:
            d.line([(w*f, 0), (w*f, h)], fill=col, width=2)
            d.line([(0, h*f), (w, h*f)], fill=col, width=2)
    elif kind == "fibonacci":
        # golden-ratio subdivisions + spiral arcs approximation
        x0,y0,x1,y1=0,0,w,h
        for i in range(6):
            if i%4==0:
                nx=x0+(x1-x0)*0.618; d.line([(nx,y0),(nx,y1)],fill=col,width=2); x0=nx
            elif i%4==1:
                ny=y0+(y1-y0)*0.618; d.line([(x0,ny),(x1,ny)],fill=col,width=2); y0=ny
            elif i%4==2:
                nx=x1-(x1-x0)*0.618; d.line([(nx,y0),(nx,y1)],fill=col,width=2); x1=nx
            else:
                ny=y1-(y1-y0)*0.618; d.line([(x0,ny),(x1,ny)],fill=col,width=2); y1=ny
    elif kind == "diagonal":
        d.line([(0, 0), (w, h)], fill=col, width=2)
        d.line([(w, 0), (0, h)], fill=col, width=2)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input"); p.add_argument("-o", "--output", required=True)
    p.add_argument("--format", choices=FORMATS, default="xpan")
    p.add_argument("--recipe", choices=RECIPES, default="positive")
    p.add_argument("--mode", choices=["frame", "outpaint-canvas", "preview"], default="frame")
    p.add_argument("--straighten", type=float, default=0.0, help="horizon correction degrees, judged visually")
    p.add_argument("--fit", choices=["crop", "pad"], default="crop")
    p.add_argument("--presentation", choices=["landscape", "phone"], default="landscape",
                   help="phone = rotate 90 CW into portrait canvas like the references")
    p.add_argument("--focal-x", type=float, default=0.5)
    p.add_argument("--focal-y", type=float, default=0.5)
    p.add_argument("--strength", type=float, default=1.0)
    p.add_argument("--grain", type=float, default=1.0)
    p.add_argument("--vignette", type=float, default=1.0, help="corner shading multiplier (0 disables)")
    p.add_argument("--hdf", type=float, default=0.0, help="GR HDF highlight diffusion 0-1")
    p.add_argument("--drc", type=float, default=0.0, help="GR dynamic-range compensation 0-1")
    p.add_argument("--clarity", type=float, default=0.0, help="GR mid-frequency clarity 0-1")
    p.add_argument("--bar-scale", type=float, default=None, help="letterbox bar scale; default xpan landscape=0.25 (van-calibrated ~5.5%% bars), phone=1.0 (full-screen reference)")
    p.add_argument("--strip-bars", action="store_true")
    p.add_argument("--grid", choices=["thirds","golden","diagonal","fibonacci"], default=None, help="overlay composition grid for checking framing")
    p.add_argument("--width", type=int, default=0, help="output content width px (0 = native)")
    args = p.parse_args()

    im = ImageOps.exif_transpose(Image.open(args.input)).convert("RGB")
    if args.straighten:
        im, tilt = straighten(im, args.straighten)
        print(f"straighten tilt={tilt:.2f}deg size={im.size}")
    if args.strip_bars:
        im = strip_bars(im)
    ratio = FORMATS[args.format]["ratio"]

    if args.mode == "preview":
        sheet = preview_sheet(im, ratio, args.focal_y, args.focal_x)
        sheet.save(args.output, quality=92)
        print(f"saved={args.output} size={sheet.size} recipes={len(RECIPES)}")
        return 0
    if args.mode == "outpaint-canvas":
        # scale original to content height, center on wider canvas
        target_w = max(im.width, round(im.height * ratio))
        if target_w == im.width:
            print("already at/above target ratio; use --mode frame", file=sys.stderr); return 2
        canvas = Image.new("RGB", (target_w, im.height), (0, 0, 0))
        mask = Image.new("L", (target_w, im.height), 255)
        x = (target_w - im.width) // 2
        canvas.paste(im, (x, 0)); mask.paste(0, (x, 0, x + im.width, im.height))
        out = Path(args.output); canvas.save(out)
        mask_path = out.with_name(out.stem + "_mask.png"); mask.save(mask_path)
        prompt_path = out.with_name(out.stem + "_prompt.txt")
        prompt_path.write_text(
            f"Outpaint to {ratio}:1. Generate ONLY the white mask area; keep the black "
            f"area pixel-identical. Continue the existing environment with identical "
            f"perspective, horizon, light direction, color temperature, depth of field "
            f"and sharpness. Match existing noise and color. Do not apply "
            f"a grade, vignette or border. No new people, vehicles, text "
            f"or signs, landmarks or duplicate subject edges. See references/prompt-templates.md for the full template.\n")
        print(f"canvas={out} {canvas.size} mask={mask_path} prompt={prompt_path} "
              f"expand_px={target_w - im.width} ({(target_w/im.width-1)*100:.0f}% wider)")
        return 0

    if args.fit == "crop":
        content = crop_to_ratio(im, ratio, args.focal_y, args.focal_x)
        if args.width and content.width != args.width:
            content = content.resize((args.width, round(args.width / ratio)), Image.LANCZOS)
    else:
        # Grade the photograph alone so padding cannot bias exposure or collect grain.
        width = args.width or max(im.width, round(im.height * ratio))
        box = (width, max(1, round(width / ratio)))
        content = ImageOps.contain(im, box, Image.LANCZOS)
    content = grade(content, args.recipe, args.strength, args.grain, vignette=args.vignette, hdf=args.hdf, drc=args.drc, clarity=args.clarity)
    if args.fit == "pad":
        canvas = Image.new("RGB", box)
        canvas.paste(content, ((box[0]-content.width)//2, (box[1]-content.height)//2))
        content = canvas
    if args.grid:
        content = composition_grid(content, args.grid)
    bar_scale = args.bar_scale if args.bar_scale is not None else (1.0 if args.presentation=='phone' else 0.25)
    out_im = letterbox(content, args.format, bar_scale)
    if args.presentation == "phone":
        out_im = out_im.rotate(-90, expand=True)  # landscape top -> portrait right
    out_im.save(args.output, quality=95, subsampling=0)
    print(f"saved={args.output} size={out_im.size} content_ratio={ratio} "
          f"format={args.format} recipe={args.recipe}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

