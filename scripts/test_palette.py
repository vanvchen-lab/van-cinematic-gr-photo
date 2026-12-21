if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import numpy as np
from PIL import Image
from cinematic_frame import grade, RECIPES, MONO, BRANDS, RICH

def test_palette():
    assert len(RECIPES) == 36
    assert set(RICH) == set(BRANDS)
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
                run(src,frame,'--recipe',name,'--bar-scale',0,*opts)
                with Image.open(frame) as output:
                    np.testing.assert_array_equal(output,image.crop((x,y,x+440,y+165)))
        for flag in ('--legacy','--original-gamut'):
            assert 'conflicts' in run(src,frame,flag,*opts,fail=True)


if __name__ == '__main__':
    test_palette()
    test_preview()
