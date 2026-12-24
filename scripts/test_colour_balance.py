"""Independent portrait, chroma and spatial guard checks. No local photo paths."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")

from unittest.mock import patch
import numpy as np
from PIL import Image
from grading import grade
from recipes import RECIPES, MONO, PHOTO_RECIPES
from safeguards import narrow_bands

# Low-saturation skin under cool and warm light, lip pigment, deep and light
# complexions. Duplicate the field outside the face to test spatial isolation.
patches = np.uint8([[165,141,145],[165,85,99],[99,77,81],[81,55,42],
                    [225,178,130],[220,171,180],[53,48,72],[116,109,96]])
data = np.tile(patches[None, :, :],(128,32,1))
photo = Image.fromarray(data)
inside = np.s_[46:82,48:80]
away = np.s_[:,160:]
face = [(14,8,114,120)]


def drift(src, dst):
    return np.ptp(np.asarray(dst,float)-np.asarray(src,float),axis=-1)


def test_portrait():
    for key in RECIPES:
        for rich,finish in ((True,True),(True,False),(False,False)):
            # This contract exercises the face layer itself. The default
            # body-only print is independently checked in test_overlay_portrait.
            opts=dict(rich=rich,finish=finish,grain_scale=0,vignette=0,strength=1.1,
                      film_portrait="body_face")
            with patch('vision.infer',return_value=face):
                graded = np.array(grade(photo,key,**opts))
            with patch('vision.infer',return_value=[]):
                unmasked = np.array(grade(photo,key,**opts))
            np.testing.assert_array_equal(graded[away],unmasked[away])
            if key == 'standard':
                np.testing.assert_array_equal(graded,data)
            elif key in MONO:
                assert not np.ptp(graded,axis=2).any(), key
                assert abs(graded[inside].mean(2)-data[inside].mean(2)).max()<45,key
            else:
                high=drift(data[inside],graded[inside]).max()
                assert high<=16,(key,high)
                assert abs(graded[inside].mean(2)-data[inside].mean(2)).max()<22,key


def test_extremes():
    rgb = np.uint8([[(42,66,99),(110,163,218),(83,151,55),(170,68,96),
                     (195,90,70),(241,211,139),(35,109,119),(125,145,164)]])
    im = Image.fromarray(rgb)
    for key in RECIPES:
        if key in MONO or key=='standard':
            continue
        g=grade(im,key,rich=True,spatial=False)
        added=np.ptp(np.asarray(g,int),axis=2)-np.ptp(rgb,axis=2)
        assert added.max()<=90,(key,added)
        assert added[0,0]<54,(key,added)



def test_local_cost():
    from decision import assess, shortlist
    # Only 3% of a face is affected. Mean facial colour barely moves.
    pale=Image.new("RGB",(100,100),(160,142,150))
    lip=pale.copy()
    lip.paste((204,100,135),(37,69,63,80))
    f=[(5,5,95,95)]
    assert assess(pale,lip,f,rich=True)["skin"]>2
    assert assess(pale,lip,[],rich=True)["skin"]==0
    # Avoid penalising saturated source colours or isolated small accents.
    scene=Image.new("RGB",(120,100),(145,161,183))
    blue=scene.copy()
    blue.paste((116,166,207),(0,0,120,20))
    dot=scene.copy()
    dot.paste((116,166,207),(0,0,4,4))
    assert assess(scene,blue,rich=True)["palette"]>assess(scene,dot,rich=True)["palette"]+.2
    assert assess(blue,blue,rich=True)["palette"]==0
    def render(im,key,**kwargs):
        return lip if key=="bad" else pale
    ranked=shortlist(pale,{"bad":92.,"good":91.},render,{"rich":True},f)
    assert next(iter(ranked))=="good"


def test_geometry():
    from decision import shortlist, tune
    large=Image.new("RGB",(1024,768),(150,155,162))
    f=[(200,140,600,500)]
    seen=[]
    def render(im,key,**kw):
        seen.append((im.size,kw["faces"]))
        return im
    shortlist(large,{"good":91.},render,{},f)
    tune(large,"good",render,{},f)
    assert seen[0][1][0]==(50,35,150,125)
    assert seen[-1][1][0]==(75,52.5,225,187.5)
    assert any(size==(144,144) and boxes and boxes[0][0]<0 and boxes[0][2]>144
               for size,boxes in seen)
    # No rerunning detectors on small pieces. A cheek is not a whole face.
    assert all(len(boxes)<=1 for _,boxes in seen)


def test_mixed():
    from decision import environmental_scores
    from matching import PROFILES
    scores={k:(94 if k=="portrait" else 80 if v[0]=="portrait" else 40) for k,v in PROFILES.items()}
    ext=Image.new("RGB",(160,120),(101,144,181))
    ext.paste((67,110,55),(0,52,160,120))
    quiet=Image.new("RGB",ext.size,(134,125,118))
    interior=Image.new("RGB",ext.size,(212,153,114))
    interior.paste((115,142,172),(70,0,90,120))
    near=[(11,15,87,101)]
    far=[(56,42,71,60)]
    for im,f in ((ext,near),(ext,[]),(quiet,far),(interior,far)):
        assert environmental_scores(im,scores,f,"portrait")==scores
    mixed=environmental_scores(ext,scores,far,"portrait")
    keys=list(mixed)[:4]
    assert "portrait" in keys and any(PROFILES[k][0]=="land" for k in keys)
    assert mixed==environmental_scores(ext.transpose(Image.Transpose.FLIP_LEFT_RIGHT),
                                       scores,[(89,42,104,60)],"portrait")
    assert scores["alpine"]==40
    # A visible background in a tighter crop still gets a competitive
    # landscape trial, but the unrendered portrait prior stays in front.
    detailed=environmental_scores(ext,scores,[(38,23,86,77)],"portrait",bodies=[(33,4,136,120)])
    nearest=max(v for k,v in detailed.items() if PROFILES[k][0]=="land")
    assert scores["portrait"]-13 < nearest < scores["portrait"]
    # A back view and an indoor blue shirt should have different shortlists.
    back=[(62,42,109,120)]
    mixed=environmental_scores(ext,scores,[],"portrait",bodies=back)
    assert any(PROFILES[k][0]=="land" for k in list(mixed)[:4])
    tee=quiet.copy()
    tee.paste((48,104,223),(24,10,131,96))
    assert environmental_scores(tee,scores,far,"portrait",bodies=[(23,8,132,115)])==scores
    assert environmental_scores(ext,scores,[],"portrait",bodies=[(1,4,152,114)])==scores
    assert environmental_scores(ext,scores,[],"land",bodies=back)==scores


def test_hints_and_groups():
    from colour_balance import with_hints, face_field, reflect_boxes
    hints=[(14/256,8/128,114/256,120/128),(.63,.12,.93,.87)]
    all_faces=with_hints(face,hints,photo.size)
    assert len(all_faces)==2
    np.testing.assert_allclose(reflect_boxes(reflect_boxes(hints,1),1),hints)
    full=face_field(photo.size,all_faces,0,128)
    striped=np.vstack([face_field(photo.size,all_faces,y,16) for y in range(0,128,16)])
    np.testing.assert_allclose(full,striped,atol=1e-6)
    assert full[64,64]==full[64,192]==1 and full[64,139]==0
    opts=dict(rich=True,finish=True,grain_scale=0)
    with patch("vision.infer",side_effect=OSError("unavailable")):
        out=grade(photo,"alpine",face_hints=hints,**opts)
    np.testing.assert_array_equal(out,grade(photo,"alpine",faces=all_faces,**opts))
    with narrow_bands(True):
        np.testing.assert_array_equal(out,grade(photo,"alpine",faces=all_faces,**opts))


def test_selective():
    m=Image.new("L",photo.size)
    m.paste(255,(0,0,120,photo.height))
    m.paste(110,(120,0,128,photo.height))
    for style in ("street","cinema","natural","editorial","auto","original"):
        result=np.array(grade(photo,"selective",subject_mask=m,subject_style=style))
        assert not np.ptp(result[:,128:],axis=2).any()
        np.testing.assert_array_equal(result[:,0,:],result[:,8,:])
        if style=="original":
            np.testing.assert_array_equal(result[:,:120],data[:,:120])
        else:
            # Keep original lip hue under both pale and shadow illumination.
            lip=np.ptp(result[0,1])
            assert 60<=lip<=np.ptp(data[0,1]),(style,lip)
            assert np.ptp(result[0,121])<lip


def test_profile_and_hands():
    img=Image.new("RGB",(192,128),(195,131,89))
    img.paste((201,10,37),(0,22,192,48))
    for name in ("golden","canon_portrait","alpine","sony_vv2","fuji_velvia","gr_snap"):
        options=dict(faces=[],rich=True,grain_scale=0,vignette=0)
        normal=grade(img,name,**options)
        safe=grade(img,name,skin_hints=[(.05,.1,.45,.96)],**options)
        x,y=np.array(normal),np.array(safe)
        np.testing.assert_array_equal(x[:,120:],y[:,120:])
        # The hint is intentionally active only in its normalized box. The
        # synthetic red strip crosses that box, so verify exact isolation at
        # both sides and a bounded correction inside it.
        np.testing.assert_array_equal(x[:, :10], y[:, :10])
        np.testing.assert_array_equal(x[:, 87:], y[:, 87:])
        assert np.ptp(np.abs(x[25:40, 10:87].astype(int) - y[25:40, 10:87].astype(int)), axis=2).max() <= 28
        assert drift(img,safe)[77,45]<=drift(img,normal)[77,45],name
        if name=="golden":
            assert drift(img,safe)[77,45]<16
        with narrow_bands(True):
            test=grade(img,name,skin_hints=[(.05,.1,.45,.96)],**options)
        np.testing.assert_array_equal(safe,test)


def test_sky_rotation():
    from decision import assess
    days=Image.new("RGB",(200,100),(100,140,190))
    shifted=days.copy()
    shifted.paste((113,122,203),(0,0,200,27))
    # Near-constant channel range, a large unwanted turn towards violet.
    assert assess(days,shifted,rich=True)["palette"]>1.
    assert assess(days,days,rich=True)["palette"]==0
    swatch=Image.fromarray(np.uint8([[(76,115,162),(105,157,199),(55,112,163),
                                     (120,164,214),(93,131,162)]]))
    def axis(im):
        r,g,b=np.asarray(im,float)[0].T
        return (g-r)/np.maximum(1,b-r)
    for name in ("canon_portrait","portrait","sony_sh","alpine","canon_land","sony_vv2","fuji_velvia","vivid"):
        out=grade(swatch,name,rich=True,spatial=False)
        assert np.max(axis(swatch)-axis(out))<.17,(name,axis(swatch),axis(out))



def test_regional_comparison():
    from decision import assess, shortlist
    from matching import PROFILES
    # Hold the unmodified regions constant. Blue clothing is not sky.
    src=Image.new("RGB",(200,160),(136,132,134))
    src.paste((92,130,169),(0,0,200,54))
    src.paste((81,122,64),(0,107,200,160))
    person=[(63,10,143,160)]
    faces=[(72,15,133,91)]
    src.paste((162,130,113),faces[0])
    src.paste((65,86,191),(63,96,143,160))
    def change(box,rgb):
        out=src.copy()
        out.paste(rgb,box)
        return assess(src,out,faces,rich=True,bodies=person)
    neutral=change((0,0,60,54),(92,130,169))
    lively=change((0,0,60,54),(86,132,182))
    purple=change((0,0,60,54),(113,104,213))
    grass=change((0,107,60,160),(20,202,18))
    shirt=change((63,96,143,160),(80,63,224))
    lips=change((91,65,112,73),(210,65,92))
    assert neutral["sky"]==neutral["foliage"]==neutral["skin"]==0.
    assert .15<neutral["sky_area"]<.24 and .15<neutral["foliage_area"]<.24
    assert 0<lively["sky_gain"]<18 and lively["sky"]<.1
    assert purple["sky"]>1. and purple["foliage"]==purple["skin"]==0.
    assert grass["foliage"]>1. and grass["sky"]==grass["skin"]==0.
    assert lips["skin"]>1. and lips["foliage"]==lips["sky"]==0.
    assert shirt["sky"]==shirt["foliage"]==0.
    # Close-up with a visible background: the landscape must be rendered
    # even when the family prior would put it below the top ten.
    scores={k:94.-i for i,k in enumerate(("portrait","canon_portrait","sony_sh","flash",
            "negative","retro","gr_snap","canon_detail","sony_in","print400"))}
    scores.update(alpine=39.,vivid=32.)
    calls=[]
    def render(im,key,**options):
        calls.append(key)
        if key=="portrait":
            out=im.copy()
            out.paste((102,31,245),(0,0,60,54))
            return out
        return im
    ranked=shortlist(src,scores,render,{"rich":True},faces,bodies=person,scene="portrait")
    assert any(PROFILES[k][0]=="land" for k in calls) and "canon_portrait" in calls
    assert next(iter(ranked))!="portrait" and len(calls)<=10
    assert set(ranked)==set(scores) and list(ranked.values())==sorted(ranked.values(),reverse=True)
    calls.clear()
    shortlist(Image.new("RGB",src.size,(178,130,111)),scores,render,{},faces,bodies=person,scene="portrait")
    assert not any(PROFILES[k][0]=="land" for k in calls)
    # A cyclist against a skyline can still be labelled as street or night.
    # Neither the first family nor prior preferences may fill all ten slots.
    street={k:90. for k,v in PROFILES.items() if v[0]=="street"}
    street.update(portrait=43.,alpine=45.)
    for scene in ("street","night","dusk","backlit","sunset"):
        calls.clear()
        shortlist(src,street,render,{},[],bodies=person,scene=scene)
        assert {"portrait","alpine"}<=set(calls) and len(calls)==10, (scene,calls)


def test_shaded_face():
    from decision import assess, shortlist
    f=[(20,20,90,100)]
    src=Image.new("RGB",(112,120),(45,64,82))
    src.paste((113,94,85),f[0])
    def shift(change):
        over=src.copy()
        over.paste((113+change,94+change,85+change),f[0])
        return over
    dark,even,light=shift(-11),shift(-2),shift(6)
    assert assess(src,dark,f)["skin"]>12
    assert assess(src,even,f)["skin"]<.1
    assert assess(src,light,f)["skin"]<.1
    # Shadowed skin should not be darkened further just because the whole
    # scene is dim. An unchanged dark complexion incurs no penalty.
    def render(im,key,**options):
        return dark if key=="flash" else light
    result=shortlist(src,dict(flash=90.,portrait=78.),render,{},f)
    assert next(iter(result))=="portrait"
    low=Image.new("RGB",src.size,(47,31,24))
    assert assess(low,low,f)["skin"]==0.
    assert assess(src,dark,[])["skin"]==0.


def test_mirror_detection():
    from colour_balance import face_boxes
    from matching import rank
    from preview import night_view
    im=Image.new("RGB",(140,120),(68,73,79))
    im.paste((20,32,42),(70,0,140,120))
    # Simulate a one-sided detector. Geometry must return to the source.
    def infer(src,kind):
        return [(93,25,127,89)] if src.getpixel((0,0))[0]==20 else []
    for picture,expected in ((im,(13,25,47,89)),(im.transpose(Image.Transpose.FLIP_LEFT_RIGHT),(93,25,127,89))):
        with patch("vision.infer",side_effect=infer),patch("matching.person_area",return_value=.28):
            assert face_boxes(picture)==(expected,)
            evidence={}
            rank(night_view(picture)[0],evidence=evidence,quiet=True)
            assert evidence["faces"]==[(13,25,47,89)]


def test_final_colour_review():
    import contextlib
    import io
    import json
    from quality import tone_review
    im=Image.new("RGB",(192,144),(71,112,161))
    im.paste((84,137,72),(0,80,192,144))
    im.paste((119,85,80),(44,24,117,96))
    report={}
    final=grade(im,"canon_land",rich=True,grain_scale=0,faces=[(44,24,117,96)],report=report)
    def check(image):
        log=io.StringIO()
        with contextlib.redirect_stderr(log):
            review=tone_review(im,image,"canon_land",report=report)
        metrics=json.loads(log.getvalue().split("colour_regions=")[1].splitlines()[0])
        assert metrics["faces"]==1 and metrics["sky_area"] and metrics["foliage_area"]
        return review,metrics
    _,a=check(final)
    damaged=final.copy()
    damaged.paste((218,48,65),(58,66,105,79))
    flag,b=check(damaged)
    assert flag and b["skin"]>a["skin"]+3
    assert b["sky"]==a["sky"] and b["foliage"]==a["foliage"]
    assert not check(im)[0]


def test_selective_environment():
    from decision import selective_scores
    src=Image.new("RGB",(240,168),(117,118,119))
    mask=Image.new("L",src.size,0)
    mask.paste(255,(85,12,145,168))
    src.paste((15,72,174),(85,12,145,168))
    src.paste((142,101,82),(88,16,142,80))
    boxes=[(88,16,142,80)]
    def trial(im):
        rendered=grade(im,"selective",subject_mask=mask,subject_original=True)
        return selective_scores(im,rendered,mask,boxes)
    quiet=trial(src)
    assert quiet["sky_area"]==0 and quiet["colour_lost"]==0
    sky=src.copy()
    sky.paste((80,131,158),(0,0,240,12))
    field=sky.copy()
    field.paste((68,128,53),(152,40,240,168))
    cold,both=trial(sky),trial(field)
    assert cold["sky_gain"]<-70 and cold["foliage_area"]==0
    assert both["colour_lost"]>cold["colour_lost"]>quiet["colour_lost"]
    assert both["foliage_gain"]<-65 and both["skin"]==0
    # No penalty for a strong original sky when its colour is left intact.
    assert selective_scores(field,field,mask,boxes)["colour_lost"]==0


def test_environment_matte():
    from decision import assess,shortlist
    from quality import tone_review
    import contextlib,io,json
    w,h=256,160
    scene=Image.new("RGB",(w,h),(73,114,161))
    scene.paste((60,134,58),(0,95,w,h))
    matte=Image.new("L",scene.size)
    # A wide detection includes space behind a rider's shoulders.
    matte.paste(255,(90,8,166,95))
    matte.paste(255,(5,95,236,h))
    scene.paste((55,87,184),(5,95,236,h))
    people=[(2,2,245,h)]
    f=[(99,12,156,78)]
    scene.paste((154,113,98),f[0])
    args=dict(faces=f,rich=True,bodies=people)
    plain=assess(scene,scene,**args)
    recovered=assess(scene,scene,matte=matte,**args)
    assert plain["sky_area"]<.06 and recovered["sky_area"]>.28
    uncertain=matte.copy()
    uncertain.info["review"]=True
    cautious=assess(scene,scene,matte=uncertain,**args)
    assert .25<cautious["sky_area"]<recovered["sky_area"] and uncertain.info["review"]
    damaged=scene.copy()
    damaged.paste((19,47,242),(8,100,232,h))
    assert assess(scene,damaged,matte=matte,**args)["sky"]==0
    # A second person missing from the matte must keep full box protection.
    extra=[(0,8,69,88)]
    damaged.paste((93,20,243),extra[0])
    assert assess(scene,damaged,f,matte=matte,bodies=people+extra)["sky"]==0
    assert assess(scene,damaged,f,matte=matte,bodies=people)["sky"]>2
    scores=dict(portrait=90.,flash=89.,canon_portrait=88.,sony_sh=87.,retro=86.,negative=85.,alpine=42.)
    calls=[]
    def trial(im,key,**opts):
        calls.append(key)
        return im
    with contextlib.redirect_stderr(io.StringIO()):
        shortlist(scene,scores,trial,{},f,bodies=people,scene="portrait",matte=matte)
    assert "alpine" in calls
    info={}
    result=grade(scene,'canon_land',rich=True,faces=f,subject_mask=matte,report=info)
    buf=io.StringIO()
    with contextlib.redirect_stderr(buf):
        tone_review(scene,result,'canon_land',report=info,bodies=people)
    regional=json.loads(buf.getvalue().split("colour_regions=")[-1].splitlines()[0])
    assert abs(regional["sky_area"]-recovered["sky_area"])<.001



def test_overcast_horizon():
    from decision import landscape_zones, assess, shortlist, environmental_scores
    from matching import PROFILES
    # A muted sky above an olive field and a layer of cool distant hills.
    # Do not treat a white ceiling over wood, or a person's coat, as nature.
    human=[(82,42,145,150)]
    img=Image.new("RGB",(200,150),(209,212,210))
    img.paste((133,147,147),(0,44,200,85))
    img.paste((126,116,58),(0,85,200,150))
    img.paste((35,70,170),human[0])
    sky,leaf=landscape_zones(np.asarray(img,np.float32),bodies=human)
    assert sky[:40].mean()>.96 and leaf[90:,:80].mean()>.96
    assert not (sky & leaf).any() and not (sky|leaf)[42:,82:145].any()
    assert all(np.array_equal(z[:,::-1],rev) for z,rev in zip((sky,leaf),
        landscape_zones(np.asarray(img,np.float32)[:,::-1],bodies=[(55,42,118,150)])))
    # A large foreground subject can hide most of the lower field. A high
    # ridgeline still gives an ordered cloud / hills transition above it.
    partial=Image.new("RGB",img.size,(210,214,214))
    partial.paste((138,154,152),(0,20,200,51))
    partial.paste((136,130,62),(0,51,200,150))
    blocked=[(20,49,200,150)]
    horizon,ground=landscape_zones(np.asarray(partial,np.float32),bodies=blocked)
    assert horizon[:18].mean()>.98 and ground[60:,:18].mean()>.98
    assert not (horizon|ground)[49:,20:].any()
    partial=partial.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    # A bright floor below a darker wall gives no such evidence.
    assert not any(z.any() for z in landscape_zones(np.asarray(partial,np.float32)))
    for tone in ((219,218,217),(218,218,232)):
        out=img.copy()
        out.paste(tone,(0,0,200,41))
        costs=assess(img,out,rich=True,bodies=human)
        assert costs['sky']<.2 and costs['foliage']==0.
    out=img.copy()
    out.paste((161,126,239),(0,0,200,41))
    assert assess(img,out,rich=True,bodies=human)['sky']>1.
    wood=img.copy()
    wood.paste((150,108,74),(0,44,200,150))
    wall=Image.new("RGB",img.size,(197,192,185))
    wall.paste((73,122,224),human[0])
    for indoor in (wood,wall):
        assert not any(z.any() for z in landscape_zones(np.asarray(indoor,np.float32),bodies=human))
    scores={k:93.-i for i,k in enumerate(("portrait","canon_portrait","sony_sh","flash",
           "negative","retro","gr_snap","canon_detail","sony_in","print400"))}
    scores.update(alpine=40.,vivid=32.)
    seen=[]
    def trial(frame,key,**options):
        seen.append(key)
        return frame
    shortlist(img,scores,trial,{},bodies=human,scene="sunset")
    assert "alpine" in seen and "portrait" in seen and len(seen)<=10
    assert environmental_scores(wood,scores,[],"portrait",bodies=human)==scores
    mixed=environmental_scores(img,scores,[],"portrait",bodies=human)
    assert any(PROFILES[k][0]=="land" for k in list(mixed)[:5])



def test_final_selective_review():
    import contextlib
    import io
    import json
    from quality import tone_review
    scene=Image.new("RGB",(200,140),(98,135,162))
    scene.paste((110,147,60),(0,65,200,140))
    mask=Image.new("L",scene.size)
    mask.paste(255,(74,15,139,140))
    scene.paste((196,141,112),(74,15,139,140))
    boxes=[(79,19,133,84),(15,12,54,50)]
    report={}
    original=grade(scene,"selective",faces=boxes,subject_mask=mask,
                   subject_original=True,report=report)
    def check(frame):
        buf=io.StringIO()
        with contextlib.redirect_stderr(buf):
            warning=tone_review(scene,frame,"selective",report=report)
        detail=json.loads(buf.getvalue().split('colour_regions=')[1].splitlines()[0])
        assert detail['faces']==2 and detail['selected_faces']==1
        return warning,detail
    warning,actual=check(original)
    assert not warning and actual['skin']==0
    assert actual['sky_gain']<-50 and actual['foliage_gain']<-60
    # Choosing to turn a second face and the landscape grey is intentional.
    assert actual['background_chroma']==0 and actual['face_shift']==0
    assert check(scene)[0]  # failed to remove colour behind the subject
    altered=original.copy()
    altered.paste((239,24,83),(85,59,124,68))
    assert check(altered)[0]



def test_city_and_amber_trials():
    from decision import shortlist
    # Neutral skyline and lit windows carry the setting even without blue sky.
    people=[(60,31,122,125)]
    src=Image.new('RGB',(180,125),(29,26,27))
    src.paste((78,68,63),(0,30,80,125))
    src.paste((176,144,110),(12,31,25,108))
    src.paste((83,47,65),people[0])
    scores=dict(neon=91.,gr_night=89.,cinema_green=88.,cinema_yellow=87.,
                cross=86.,bluehour=85.,portrait=54.,alpine=49.)
    def compare(im,scene):
        calls=[]
        def run(im,key,**options):
            calls.append(key)
            return im
        ranked=shortlist(im,scores,run,{},bodies=people,scene=scene)
        assert next(iter(ranked))=="neon" and len(calls)<=10
        return calls
    for scene in ("land","sunset","dusk","night"):
        assert set(compare(src,scene))>={"alpine","portrait"}
    for scene in ("gray","portrait"):
        assert "alpine" not in compare(src,scene)
    # No background remains in a tight headshot next to a uniform wall.
    wall=Image.new('RGB',src.size,(52,48,40))
    wall.paste((197,104,72),people[0])
    assert "alpine" not in compare(wall,"night")


def test_delivery_pressure():
    import contextlib,io
    from decision import assess, tune, clipped_tiles
    from photo_config import QUALITY
    im=Image.new("RGB",(240,144),(103,136,173))
    bad=im.copy()
    # Less than 1% of the frame but half of a single local tile.
    bad.paste((0,124,153),(0,0,10,12))
    small=assess(im,bad)
    ok=assess(im,im)
    assert ok["clip_risk"]==0 and small["clip_risk"]>2
    assert clipped_tiles(im,bad)[1]>QUALITY["local_channel"]
    def trial(image,key,strength,**kw):
        return bad if strength>1 else im
    with contextlib.redirect_stderr(io.StringIO()):
        picked=tune(im,"portrait",trial,{"rich":True},[])
    assert picked["strength"]<=1
    # Preserve low values adjacent to black without lifting an original silhouette.
    for key in ("gr_night","golden","bluehour","positive","retro","flash"):
        shadow=Image.fromarray(np.tile(np.arange(32,dtype=np.uint8),(45,4))).convert("RGB")
        out=grade(shadow,key,rich=True,grain_scale=0,faces=[])
        a,b=np.asarray(shadow.convert("L")),np.asarray(out.convert("L"))
        assert np.percentile(b[(a>=6)&(a<=10)],5)>=5,key
        assert np.percentile(b[a==0],95)<=12,key
        assert assess(shadow,shadow)["clip_risk"]==0
    collapsed=shadow.copy()
    collapsed.paste((0,0,0),(0,0,128,45))
    assert assess(shadow,collapsed)["clip_risk"]>3



def test_shadow_headroom():
    """Never let outdoor contrast bury an existing face in shadow."""
    from colour_balance import BALANCE, protect_face
    # Deep, warm and cool light. Keep enough steps for genuine modelling.
    levels=np.arange(10,221,dtype=np.float32)
    base=np.broadcast_to(levels[None,:,None],(3,len(levels),3)).copy()
    base[1]+=np.array([8.,0.,-7.])
    base[2]+=np.array([-6.,0.,9.])
    base/=255
    pixels=np.ones(base.shape[:2],np.float32)
    for k in BALANCE:
        # Exercise the same light change with a simultaneous tint.
        tint=np.array([.01,-.003,-.009],np.float32)
        graded=np.clip(base-14/255+tint,0,1)
        guarded=protect_face(k,base,graded,pixels)
        luma=lambda a: (.299*a[...,0]+.587*a[...,1]+.114*a[...,2])*255
        original=luma(base);out=luma(guarded)
        shade=original<100
        assert (original-out)[shade].max()<3.5,(k,(original-out)[shade].max())
        assert np.min(np.diff(out,axis=1))>.6,k
        assert (out<=original+.01).all(),k
        assert (original-out)[original>185].mean()>5.,k
        np.testing.assert_array_equal(protect_face(k,base,graded,0*pixels),graded)
        # Preserve intended lightening and avoid a shift when there is no grade.
        np.testing.assert_allclose(protect_face(k,base,base,pixels),base,atol=1e-7)
        assert np.all(luma(protect_face(k,base,base+.05,pixels))>original)
    # Check the final 8-bit image, including arbitrary strip boundaries.
    for warm in ((50,36,29),(81,88,111),(104,89,85)):
        src=Image.new('RGB',(181,147),(58,110,174))
        src.paste(warm,(48,18,132,128))
        box=[(48,18,132,128)]
        roi=np.s_[55:90,73:107]
        for k in BALANCE:
            # This sweep measures the optional face guard, including its
            # original shadow limit. Exercise the default print separately.
            opts=dict(faces=box,rich=True,strength=1.20,grain_scale=0,
                      film_portrait="body_face")
            out=grade(src,k,**opts)
            diff=np.asarray(src.convert('L'),float)-np.asarray(out.convert('L'),float)
            assert np.median(diff[roi])<=4,(k,warm,np.median(diff[roi]))
            if warm[0]==50:
                with narrow_bands(True):
                    assert out.tobytes()==grade(src,k,**opts).tobytes(),k



def test_body_only_shadow_review():
    """Face geometry must still flag shadow losses without changing the print."""
    import contextlib, io
    from quality import tone_review
    box=[(48,18,132,128)]
    for colour in ((50,36,29),(81,88,111),(104,89,85)):
        src=Image.new("RGB",(181,147),(58,110,174))
        src.paste(colour,box[0])
        for hints in ((),((.2,.1,.8,.99),)):
            rep={}
            kw=dict(rich=True,strength=1.20,grain_scale=0,skin_hints=hints)
            out=grade(src,"film_grit",faces=box,report=rep,**kw)
            assert rep["film_portrait"]=="body_only"
            assert rep["faces"]==tuple(box)
            assert rep["body_hand_regions"]==len(hints)
            with narrow_bands(True):
                np.testing.assert_array_equal(out,grade(src,"film_grit",faces=(),**kw))
            log=io.StringIO()
            with contextlib.redirect_stderr(log):
                assert tone_review(src,out,"film_grit",report=rep)
            checks=log.getvalue().split("check=")[-1].strip().split(",")
            assert ("no_body_hand_support" in checks)==(not hints),checks
            if colour[0]!=50:
                assert "skin" in checks,checks
            if hints and colour[0]==81:
                assert "body_unassessed" in checks,checks
            if hints and colour[0]==104:
                assert "body_colour" in checks,checks


def test_protection_is_not_scene_evidence():
    """An isolated composition cue must not overrule the visible scene."""
    from matching import rank, PROFILES
    from preview import recommend
    from decision import environmental_scores
    import contextlib, io
    # A face-like pattern without a person can occur on signage or objects.
    hints=[(.14,.19,.36,.45)]
    actual=(14,19,36,45)
    photo=Image.new('RGB',(100,100),(109,146,194))
    photo.paste((71,105,53),(0,56,100,100))
    for area,body,confirmed in ((0.,[],False),(.04,[(65,10,90,82)],False),
                                (.12,[(12,12,42,92)],True)):
        def detect(im,*,boxes=None):
            if boxes is not None:
                boxes.extend(body)
            return area
        with patch('vision.infer',return_value=[]),patch('matching.person_area',side_effect=detect):
            base={}; evidence={}
            scores=rank(photo,evidence=base,quiet=True)
            hinted=rank(photo,evidence=evidence,quiet=True,face_hints=hints)
            assert base['scene']=='land'
            assert evidence['scene']==('portrait' if confirmed else 'land'),evidence
            assert bool(evidence['faces']) and np.allclose(evidence['faces'][0],actual)
            assert PROFILES[next(iter(hinted))][0]==evidence['scene']
            assert rank(photo,quiet=True,face_hints=hints)==hinted
            if not confirmed:
                assert scores==hinted
            with patch('preview.environmental_scores',wraps=environmental_scores) as adjust, \
                 patch('subject_colour.load_mask',side_effect=ValueError), \
                 contextlib.redirect_stderr(io.StringIO()),contextlib.redirect_stdout(io.StringIO()):
                recommend(photo,None,{},rich=True,face_hints=hints)
            assert bool(adjust.call_args.args[2])==confirmed
    # Preserve an independently detected face even with no body or an extra
    # unconfirmed proposal. Both rectangles still inform local protection.
    with patch('vision.infer',return_value=[(45,21,70,47)]),patch('matching.person_area',return_value=0.):
        evidence={}
        rank(photo,quiet=True,evidence=evidence,face_hints=hints)
        assert evidence['scene']=='portrait' and len(evidence['faces'])==2
        assert evidence['scene_faces']==[(45.,21.,70.,47.)]


def test_olive_shifts():
    """Shift green midtones without erasing olive, grass and deep green differences."""
    from decision import assess
    y,x=np.meshgrid(np.arange(150),np.arange(280),indexing='ij')
    b=8+(x//28)*6+y*.39
    g=b+20+1.65*(x%28)
    r=g-(g-b)*((y%15)/18)
    source=np.rint(np.stack((r,g,b),axis=2)).astype(np.uint8)
    im=Image.fromarray(source)
    for key in ('cross','gr_night','sony_fl','sony_sh'):
        done=grade(im,key,rich=True,spatial=False)
        stats=assess(im,done,rich=True)
        assert stats['foliage_area']>.9
        assert stats['foliage']<3, (key,stats['foliage'])
        # Independent chroma measure. Neutralising the scene must not pass.
        assert np.ptp(np.asarray(done,float),axis=2).mean() > .85*np.ptp(source,axis=2).mean(),key
        assert np.percentile(np.ptp(np.asarray(done,float)-source,axis=2),80)>8,key

    from colour_balance import limit_palette, luminance, preserve_foliage
    # A rotation correction alone keeps luminance and green-blue separation.
    gray=np.linspace(.04,.80,51,dtype=np.float32)
    green=gray+.1
    source=np.stack((green-.025,green,green-.09),axis=-1)[None]
    turn=np.array([-.135,.04,.04],np.float32)
    developed=np.clip(source+turn,0,1)
    result=preserve_foliage(source,luminance(source),np.ptp(source,axis=2),developed)
    np.testing.assert_allclose(luminance(result),luminance(developed),rtol=0,atol=2e-7)
    np.testing.assert_allclose(result[...,1]-result[...,2],developed[...,1]-developed[...,2],rtol=0,atol=2e-7)
    assert np.isfinite(result).all() and result.min()>=0 and result.max()<=1
    assert np.mean(result[...,0]-developed[...,0])>.04
    assert np.all(result[...,1]>=result[...,0])
    assert np.all(result[...,1]>result[...,2])
    # Newly added turn only, including turquoise and near-neutral samples.
    rgb=np.random.default_rng(891).random((149,251,3),dtype=np.float32)
    same=preserve_foliage(rgb,luminance(rgb),np.ptp(rgb,axis=2),rgb)
    np.testing.assert_array_equal(rgb,same)
    cyan=rgb[...,2]>rgb[...,0]+.03
    rotated=np.roll(rgb,1,axis=-1)
    limited=preserve_foliage(rgb,luminance(rgb),np.ptp(rgb,axis=2),rotated)
    np.testing.assert_array_equal(rotated[cyan],limited[cyan])
    flat=np.repeat(gray[None,:,None],3,axis=2)
    tinted=np.clip(flat+turn,0,1)
    np.testing.assert_array_equal(limit_palette('cross',flat,luminance(flat),tinted),tinted)


def test_mint_rotation():
    """Test families of water and fabric pigments independently of detection."""
    from colour_balance import BALANCE
    level,span,tilt=np.meshgrid(np.arange(60,176,10),np.arange(18,69,5),
                                np.linspace(.28,.97,14),indexing='ij')
    raw=np.rint(np.stack((level,level+span,level+span*tilt),axis=-1))
    raw=raw.reshape(-1,len(tilt[0,0]),3).astype(np.uint8)
    im=Image.fromarray(raw)
    shifted=[]
    chroma=[]
    for key in BALANCE:
        a=np.asarray(grade(im,key,rich=True,spatial=False),np.int16)
        # Count strong reversals of the source red-blue ordering, allowing
        # the normal split tone of warmer profiles and less saturated dyes.
        shifted.append(float((a[...,0]>a[...,2]+12).mean()))
        chroma.append(float(np.ptp(a,axis=2).mean()))
    assert max(shifted)<.10 and np.mean(shifted)<.02, (max(shifted),np.mean(shifted))
    assert np.mean(chroma)>1.12*np.ptp(raw,axis=2).mean()
    assert np.std(chroma)>6

    from colour_balance import preserve_aqua, luminance
    rng=np.random.default_rng(512)
    source=rng.random((128,220,3),dtype=np.float32)
    out=rng.random(source.shape,dtype=np.float32)
    y=luminance(source)
    s=np.ptp(source,axis=2)
    np.testing.assert_array_equal(source,preserve_aqua(source,y,s,source))
    limit=preserve_aqua(source,y,s,out)
    assert np.isfinite(limit).all() and limit.min()>=0 and limit.max()<=1
    np.testing.assert_allclose(luminance(limit),luminance(out),rtol=0,atol=3e-7)
    warm=source[...,0]>=source[...,1]
    np.testing.assert_array_equal(limit[warm],out[warm])
    # Neighbouring swatches differ by a single input level. Look for abrupt
    # transitions that broad, single-colour samples cannot expose.
    v,d,t=np.meshgrid(np.arange(56,181,24),[12,19,29,42,57],
                      np.arange(-32,64),indexing='ij')
    samples=np.concatenate([np.stack(ch,axis=-1) for ch in
                          ((v,v+d,v+t),(v,v+t,v+d),(v+t,v+d,v))])
    chart=Image.fromarray(samples.reshape(-1,96,3).astype(np.uint8))
    peak=[]
    for key in BALANCE:
        developed=np.asarray(grade(chart,key,rich=True,spatial=False),np.int16)
        peak.append(np.ptp(np.diff(developed,axis=1),axis=2))
    assert np.mean(np.asarray(peak)>6)<.0015


def test_mono_grain_range():
    """Grain alone must not eliminate dark steps that survive the contrast curve."""
    a=np.tile(np.arange(256,dtype=np.uint8),(240,1))
    src=Image.fromarray(a).convert('RGB')
    for k in sorted(MONO):
        opts=dict(rich=True,vignette=0,faces=())
        clean=np.asarray(grade(src,k,grain_scale=0,**opts))
        grain=np.asarray(grade(src,k,grain_scale=1,**opts))
        with narrow_bands(True):
            np.testing.assert_array_equal(grain,grade(src,k,grain_scale=1,**opts))
        assert not np.ptp(grain,axis=2).any()
        lost=(a>12)&(clean[:,:,0]>=5)&(grain[:,:,0]<5)
        assert not lost.any(),(k,lost.sum())
        if k=='hicontrast':
            curve=clean[0,:,0].astype(int)
            assert curve[0]==0 and curve[-1]==255
            assert np.diff(curve).min()>=0 and curve[159]-curve[96]>90
            assert len(np.unique(curve[:16]))>=10
            assert len(np.unique(curve[-45:]))>=19
            assert not ((a<243)&(grain[:,:,0]>250)).any()
        if k!='softmono':
            assert np.std(grain[:,75:175,0].astype(float),axis=0).mean()>2,k


if __name__=='__main__':
    test_olive_shifts()
    test_mono_grain_range()
    test_mint_rotation()
    test_protection_is_not_scene_evidence()
    test_shadow_headroom()
    test_body_only_shadow_review()
    test_portrait()
    test_extremes()
    test_local_cost()
    test_geometry()
    test_mixed()
    test_hints_and_groups()
    test_selective()
    test_profile_and_hands()
    test_sky_rotation()
    test_regional_comparison()
    test_shaded_face()
    test_mirror_detection()
    test_final_colour_review()
    test_selective_environment()
    test_environment_matte()
    test_overcast_horizon()
    test_final_selective_review()
    test_city_and_amber_trials()
    test_delivery_pressure()
    print('colour balance PASS')
