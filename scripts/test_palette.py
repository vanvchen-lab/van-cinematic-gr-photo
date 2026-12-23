if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import numpy as np
from PIL import Image
from cinematic_frame import grade, RECIPES, MONO, BRANDS, RICH

def test_palette():
    assert len(RECIPES) == 37
    # RICH also retains the legacy positive entry for compatibility. Every
    # spatial brand must have a matching rich profile.
    assert set(BRANDS) <= set(RICH)
    cards = Image.fromarray(np.array([[(128,128,128),(212,159,127),(25,35,48),
                                      (86,145,179),(93,154,90),(185,83,144),
                                      (255,0,0),(248,242,236)]], np.uint8))
    for name in RECIPES:
        def render(**kw):
            return np.asarray(grade(cards,name,spatial=False,**kw)).astype(int)[0]
        old, rich = render(), render(rich=True)
        if name in MONO or name == 'standard':
            np.testing.assert_array_equal(old,rich)
        else:
            np.testing.assert_array_equal(old[[0,1,2,6,7]],rich[[0,1,2,6,7]])
            assert np.ptp(rich[3:6],axis=1).sum() > np.ptp(old[3:6],axis=1).sum(), name
        np.testing.assert_array_equal(render(strength=0),render(strength=0,rich=True))


def test_preview():
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from test_audit import run

    with TemporaryDirectory() as folder:
        src, sheet, frame = [Path(folder)/(k+'.png') for k in ('src','sheet','frame')]
        Image.new('RGB',(440,165),(86,145,179)).save(src)
        opts = ['--strength','1','--grain','1','--rich','--grid','none','--overwrite']
        run(src,sheet,'--mode','preview',*opts)
        with Image.open(sheet) as image:
            for name in ('gr_snap','fuji_velvia','canon_land','sony_fl'):
                row,col = divmod(list(RECIPES).index(name),2)
                x,y = 440*col,191*row+26
                run(src,frame,'--recipe',name,'--bar-scale',0,'--no-deliver-rotate',*opts)
                with Image.open(frame) as output:
                    np.testing.assert_array_equal(output,image.crop((x,y,x+440,y+165)))
        for flag in ('--legacy','--original-gamut'):
            assert 'conflicts' in run(src,frame,flag,*opts,fail=True)



def test_rich_midtone_separation():
    # Muted landscape swatches, a deep blue and a neutral ramp.
    swatches = Image.fromarray(np.array([[(114,132,106),(89,110,133),
                                         (160,154,119),(21,67,164)]],np.uint8))
    for key in ('canon_portrait','positive','fuji_reala','sony_fl'):
        def spans(rich):
            pixels = np.asarray(grade(swatches,key,spatial=False,rich=rich),float)
            return np.ptp(pixels,axis=2)[0]
        diff = spans(True)-spans(False)
        assert diff[:3].mean()>10 and diff[3]>3, (key,diff)
    ramp = Image.fromarray(np.arange(256,dtype=np.uint8)[None,:]).convert('RGB')
    for key in RECIPES:
        np.testing.assert_array_equal(grade(ramp,key,spatial=False),
                                      grade(ramp,key,spatial=False,rich=True))


def test_brand_separation():
    from colour_response import RICH_PRINT
    assert set(BRANDS) <= set(RICH_PRINT)
    chart = Image.fromarray(np.array([[(80,136,180),(96,138,89),(168,92,96),
                                      (90,92,121),(203,177,144)]],np.uint8))
    rgb = {k: np.asarray(grade(chart,k,rich=True,spatial=False),int)[0] for k in BRANDS}
    colour = {k: np.ptp(v,axis=1) for k,v in rgb.items()}
    assert colour['gr_snap'][2] > colour['gr_mist'][2]+30
    assert colour['gr_night'][3] > colour['gr_mist'][3]+30
    assert rgb['canon_portrait'].mean() > rgb['canon_detail'].mean()+8
    assert colour['canon_land'][1] > colour['canon_portrait'][1]+15
    assert rgb['sony_sh'].mean() > rgb['sony_fl'].mean()+20
    assert colour['sony_vv2'][1] > colour['sony_in'][1]+30
    assert colour['fuji_velvia'][0] > colour['fuji_reala'][0] > colour['fuji_eterna'][0]
    assert rgb['fuji_chrome'][0].mean() < rgb['fuji_reala'][0].mean()-15


if __name__ == '__main__':
    test_palette()
    test_rich_midtone_separation()
    test_brand_separation()
    test_preview()
