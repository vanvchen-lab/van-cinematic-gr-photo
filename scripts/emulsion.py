"""Creative sRGB print responses for the optional spatial finish."""
import numpy as np

# Midtone pivot, red/leaf/blue density, foliage hue, cool hue, skin lift, blush.
# Positive density darkens the corresponding colour without clipping its peak.
RESPONSE = {
    'gr_snap':        (.085,.035,.055,.048,.048,.023,.006,.002),
    'gr_mist':        (-.075,-.026,-.035,-.020,.017,.010,.013,.004),
    'gr_night':       (.020,.018,.036,.030,.016,.044,.012,.002),
    'canon_portrait': (-.045,-.012,-.018,-.012,.006,.008,.026,.012),
    'canon_detail':   (.048,.016,.010,.009,.008,.004,.008,.004),
    'canon_land':     (.072,.028,.042,.054,-.018,.010,.010,.006),
    'fuji_chrome':    (.035,.051,.045,.072,.057,.055,.004,.003),
    'fuji_velvia':    (.095,.042,.056,.065,.030,-.023,.004,.004),
    'fuji_eterna':    (-.100,.008,-.028,-.014,.022,.028,.010,.003),
    'fuji_reala':     (.042,.021,.014,.019,.012,.010,.011,.006),
    'sony_fl':        (.065,.031,.033,.055,-.045,.038,.005,.001),
    'sony_in':        (-.078,-.018,-.029,-.020,-.014,.013,.009,.003),
    'sony_sh':        (-.040,-.033,-.036,-.027,-.006,.011,.017,.007),
    'sony_vv2':       (.055,.022,.028,.028,-.024,.016,.008,.004),
}
LUMA = np.array([.213,.715,.072],np.float32)


def develop(key, rgb, l, skin, tone, chroma):
    pivot,red,green,blue,leaf,sea,light,blush = RESPONSE[key]
    r,g,b = rgb.transpose(2,0,1)
    span = np.ptp(rgb,2)
    # Fade through greys and speculars. Normalized dominance lets yellow
    # leaves transition continuously into orange without a hard hue gate.
    norm = np.maximum(.16,span)
    warm = np.maximum(0,r-np.maximum(g,b))/norm
    foliage = np.maximum(0,g-np.maximum(b,r-.045))/norm
    sky = np.maximum(0,b-np.maximum(r,g-.035))/norm
    window = 4*l*(1-l)
    field = window*(1-skin)*np.minimum(1,span/.22)
    density = warm*red+foliage*green+sky*blue
    tone = tone + pivot*(l-.5)*window*(1-skin) - field*density + light*skin*window
    delta = (field*leaf*foliage)[...,None]*np.array([1.,0.,-.48],np.float32)
    delta += (field*sea*sky)[...,None]*np.array([-.55,.51,0.],np.float32)
    delta += (skin*blush*window)[...,None]*np.array([1.,-.35,.08],np.float32)
    if key in ('gr_snap','sony_vv2','fuji_velvia'):
        delta += (rgb-l[...,None])*(.13*field*(1-span))[:, :, None]
    if key=='canon_portrait':
        # Retain red fabric density and a quieter, deeper blue behind faces.
        tone -= .052*sky*field
        delta += (rgb-l[...,None])*(.08*warm*field)[...,None]
    if key=='sony_sh':
        # Open blue daylight and mute dense fabric without bleaching faces.
        tone += .035*window*(1-skin)*np.clip((.88-l)/.30,0,1)
        delta -= (rgb-l[...,None])*(.13*field)[...,None]
        delta += (field*sky)[...,None]*np.array([-.012,.020,.008],np.float32)
    if key=='gr_night':
        # Let dark midtones cool, keep sodium lights warm and avoid a black pedestal.
        shade = np.minimum(1,span/.09)*np.clip((.42-l)/.32,0,1)*np.clip((l-.025)/.16,0,1)
        glow = np.minimum(1,span/.12)*np.clip((l-.34)/.30,0,1)*window
        delta += (shade*(1-skin))[...,None]*np.array([-.024,.008,.024],np.float32)
        delta += (glow*(1-.8*skin))[...,None]*np.array([.039,.006,-.043],np.float32)
    if key=='sony_vv2':
        # Retain the colour of LEDs, opening the lower midrange gradually.
        tone += .036*window*np.clip((.52-l)/.32,0,1)*(1-.65*skin)
    if key.startswith('sony'):
        delta -= chroma*((1-np.minimum(1,span/.13))*.48)[...,None]
    delta -= (delta@LUMA)[...,None]
    return np.clip(tone,0,1),chroma+delta
