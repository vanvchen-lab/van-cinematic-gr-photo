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
    from recipes import BRANDS
    for k in BRANDS:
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

def print_axis():
    from recipes import BRANDS
    a=np.broadcast_to(np.arange(150,241,dtype=np.uint8)[:,None,None],(91,4,3)).copy()
    for i in range(3):
        a[:,i+1,i]+=6
    error=[]
    for key in BRANDS:
        b=np.asarray(grade(Image.fromarray(a),key,spatial=False),float)
        drift=(b-b.mean(2,keepdims=True))-(a-a.mean(2,keepdims=True))
        error.append(abs(drift).mean())
        assert np.diff(b.mean(2),axis=0).min()>-.34,key
    assert np.mean(error)<.60,error

def isolate_accents():
    src=Image.new("RGB",(160,120),"grey")
    src.paste((190,66,34),(48,48,64,64))
    out=src.copy()
    out.paste((120,95,85),(48,48,64,64))
    assert assess(src,out)["palette"]>assess(src,src)["palette"]+1

def pair_formats():
    from protection import compare_frames
    for size,group,expected in [((532,200),'landscape','xpan'),((400,200),'landscape','univisium'),
                                ((180,400),'portrait','portrait20'),((240,520),'portrait','portrait195')]:
        im=Image.new('RGB',size,'gray')
        key,rows=compare_frames(im,group,[],None,{},False)
        assert key==expected and len(rows)==2,(key,rows)
    wide=Image.new("RGB",(600,200),"gray")
    key,rows=compare_frames(wide,'landscape',[],None,{},False,480)
    assert key=='xpan' and rows['univisium']['reason']=='would_upscale'
    src=Image.new('RGB',(400,300),'gray')
    key,rows=compare_frames(src,'landscape',[(80,60,320,240)],None,{},False)
    assert key=='univisium' and rows['xpan']['expand']
    key,rows=compare_frames(src,'landscape',[(0,0,400,300)],None,{},False)
    assert key=='univisium' and all(r['expand'] for r in rows.values())

for case in (print_axis,isolate_accents,pair_formats):
    case()
    print(case.__name__,'PASS')

def quiet_margins():
    # A concentrated horizontal story with empty margins suits a wide frame.
    img=Image.new('RGB',(480,280),(120,130,140))
    for x in range(50,440,25):
        img.paste((220,120,40),(x,107,x+12,170))
    from protection import compare_frames
    key,rows=compare_frames(img,'landscape',[],None,{},False)
    assert key=='xpan',rows
    key,rows=compare_frames(img,'landscape',[(40,33,445,242)],None,{},False)
    assert key=='univisium' and rows['xpan']['expand']
quiet_margins()

def colour_identity():
    from recipes import BRANDS
    from itertools import combinations
    grid=np.array([(r,g,b) for r in range(40,221,45) for g in range(40,221,45)
                   for b in range(40,221,45)],np.uint8).reshape(5,25,3)
    def chroma(x):
        a=np.asarray(x,float)
        return a-a.mean(2,keepdims=True)
    def distance(a,b):
        return np.abs(a-b).mean()
    im=Image.fromarray(grid)
    looks={k:chroma(grade(im,k,spatial=False)) for k in BRANDS}
    shift=np.mean([distance(chroma(im),a) for a in looks.values()])
    gap=np.mean([distance(looks[i],looks[j]) for i,j in combinations(looks,2)
                 if i.split('_')[0]!=j.split('_')[0]])
    print('palette movement, cross-brand separation',shift,gap)
    assert shift>10 and gap>12
colour_identity()

def reference_tones():
    ramp=np.broadcast_to(np.arange(25,216,dtype=np.uint8)[None,:,None],(20,191,3))
    im=Image.fromarray(ramp)
    def distribution(k):
        y=np.asarray(grade(im,k,grain_scale=0,vignette=0).convert('L'),float)
        return np.percentile(y,[10,50,90])
    a,b=distribution('gr_snap'),distribution('gr_mist')
    assert a[2]-a[0]>b[2]-b[0] and a[1]<b[1]
    assert distribution('fuji_velvia')[0]<distribution('fuji_eterna')[0]
    assert distribution('sony_sh')[1]>distribution('sony_fl')[1]
    assert distribution('canon_portrait')[1]>a[1]
    np.testing.assert_array_equal(grade(im,'standard'),im)

reference_tones()
