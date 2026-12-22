"""Procedural scenes only. No sample paths, per-image tuning or detector weights."""
if not __debug__:
    raise SystemExit('optimized Python disables assertions')
from unittest.mock import patch
import numpy as np
from PIL import Image
from matching import rank
from decision import assess
from composition import choose
from grading import grade

def scene(image):
    evidence={}
    rank(image,evidence=evidence,quiet=True)
    return evidence['scene']

def neutrality():
    # Almost neutral mist with a tiny colour imbalance should not turn into a portrait.
    with patch('vision.infer',return_value=[(10,10,100,90)]),patch('matching.person_area',return_value=.4):
        for w,h in [(180,120),(350,510),(510,350)]:
            grey=np.linspace(32,221,w,dtype=np.uint8)
            pixels=np.stack((grey,grey+1,grey+2),axis=1)
            assert scene(Image.fromarray(np.tile(pixels,(h,1,1))))=='gray'

def accents():
    # A small bright subject on a muted scene must not disappear into monochrome.
    with patch('vision.infer',side_effect=OSError),patch('matching.person_area',side_effect=OSError):
        for hue in [(190,60,55),(40,100,200),(50,165,65)]:
            for x in [10,120,240]:
                src=Image.new('RGB',(300,180),(140,140,140))
                src.paste(hue,(x,78,x+42,112))
                assert scene(src)!='gray'

def cast():
    neutral=Image.new('RGB',(100,60),(196,195,194))
    tinted=Image.new('RGB',neutral.size,(180,210,182))
    assert assess(neutral,tinted)['cast']>assess(neutral,neutral)['cast']+1

def framing():
    for w in (400,640,800):
        img=Image.new('RGB',(w,300),'gray')
        face=(w//2-30,75,w//2+30,138)
        box=choose(img,.8,[face],faces=[face],direction='right')
        rev=choose(img,.8,[face],faces=[face],direction='left')
        assert box[2]-face[2]>face[0]-box[0] and abs(box[0]+rev[2]-w)<=1
        assert box[0]<=face[0] and box[2]>=face[2]

for case in (neutrality,accents,cast,framing):
    case()
    print(case.__name__,'PASS')

def print_whites():
    ramp=np.repeat(np.arange(256,dtype=np.uint8)[:,None,None],3,axis=2)
    for key in ('positive','portrait','gr_mist','canon_portrait','sony_in','fuji_reala'):
        result=np.asarray(grade(Image.fromarray(ramp),key,spatial=False),float)[:,0]
        assert np.ptp(result[165:231],axis=1).mean()<8,key
        assert np.diff(result.mean(axis=1)).min()>=-.34,key

def close_up():
    # Large faces cannot use the same gaze offset as distant figures.
    im=Image.new("RGB",(600,400),"gray")
    face=(190,60,410,300)
    box=choose(im,.75,[face],faces=[face],direction='right')
    left,right=face[0]-box[0],box[2]-face[2]
    assert min(left,right)>=20 and right>left,(left,right)

for case in (print_whites,close_up):
    case()
    print(case.__name__,'PASS')

from preview import source_weight
assert source_weight("street","street",(.0,.0))==.30
assert source_weight("portrait","land",(75,74))<source_weight("portrait","land",(89,54))
assert .65<=source_weight("land","street",(88,75))<=.8
print("source confidence PASS")

def room_and_night():
    from preview import night_view
    with patch('vision.infer',return_value=[]),patch('matching.person_area',return_value=0):
        for w,h in [(120,90),(181,263),(311,177)]:
            y,x=np.indices((h,w))
            for tint in [(1,.68,.36),(1,.76,.53)]:
                light=145+35*np.cos(x*9/w)+30*np.sin(y*12/h)
                room=Image.fromarray((light[...,None]*tint).astype('uint8'))
                assert scene(room) not in ('sunset','dusk')
                dark=Image.fromarray(np.asarray(room)//4)
                reverse=dark.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                assert np.array_equal(night_view(dark)[0],night_view(reverse)[0])

def film_limits():
    grid=np.indices((32,32,32)).reshape(3,128,256).transpose(1,2,0)
    a=np.rint(grid*255/31).astype('uint8')
    for k in ('fuji_chrome','fuji_eterna','fuji_velvia','fuji_reala'):
        for rich in (False,True):
            b=np.asarray(grade(Image.fromarray(a),k,rich=rich,grain_scale=0,vignette=0))
            loss=((b<=1)&(a>7))|((b>=254)&(a<248))
            print(k,rich,loss.mean())
            assert loss.mean()<.002

room_and_night()
film_limits()

def mask_geometry():
    from preview import recommend
    pixels=np.zeros((39,71,3),dtype='uint8')
    pixels[:,48:]=80
    src=Image.fromarray(pixels)
    mask=src.convert("L")
    selection={}
    def trial(view,context,state,subject,auto,**options):
        for k in ("focus_mask","depth_map"):
            assert np.array_equal(view.convert("L"),options[k])
        assert view.getpixel((0,0))[0]==80
        state["mask"]=options["focus_mask"]
        return {}
    with patch("preview._recommend",side_effect=trial):
        recommend(src,None,selection,focus_mask=mask,depth_map=mask)
    assert np.array_equal(selection["mask"],mask)
    assert np.array_equal(src,pixels)

mask_geometry()
print("room, night, masks and film limits PASS")
