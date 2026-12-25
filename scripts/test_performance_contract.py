"""Functional safeguards for the performance-only rendering path."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
import os
import unittest
from unittest.mock import patch
import numpy as np
from PIL import Image, ImageDraw

from grading import grade
from render_runtime import worker_count
from safeguards import narrow_bands
from subject_colour import _native_refine

def old_refine(im,mask,guide):
    """Pre-optimization reference, same 512x768 halo and coefficients."""
    refined=mask.copy()
    radius=min(12,max(2,round(max(im.size)/600)))
    calls=0
    for y in range(0,im.height,512):
        for x in range(0,im.width,768):
            end=min(x+768,im.width),min(y+512,im.height)
            box=max(0,x-3*radius),max(0,y-3*radius),min(im.width,end[0]+3*radius),min(im.height,end[1]+3*radius)
            a=np.asarray(mask.crop(box),np.float32)/255
            if a.min()==a.max():
                continue
            edge=4*a*(1-a)
            detail=guide(np.asarray(im.crop(box)),a,radius,55.)
            calls+=1
            output=Image.fromarray(np.rint(255*np.clip(a+.8*edge*(detail-a),0,1)).astype('uint8'))
            refined.paste(output.crop((x-box[0],y-box[1],end[0]-box[0],end[1]-box[1])),(x,y))
    return refined,calls


class RenderPerformanceContract(unittest.TestCase):
    def test_three_channel_reductions_exact(self):
        from rgb_math import rgb_min, rgb_max, rgb_span
        rng=np.random.default_rng(91)
        for dtype in (np.float32,np.float64,np.uint8,np.int16):
            src=(rng.random((31,33,3))*255).astype(dtype)
            if dtype==np.int16:
                src-=128
            for arr in (src,src[::2,::-2,:],src[:,:,::-1]):
                self.assertEqual(rgb_span(arr).dtype,np.ptp(arr,axis=2).dtype)
                np.testing.assert_array_equal(rgb_min(arr),arr.min(axis=2))
                np.testing.assert_array_equal(rgb_max(arr),arr.max(axis=2))
                np.testing.assert_array_equal(rgb_span(arr),np.ptp(arr,axis=2))
        edge=np.array([[[np.nan,.0,-.0],[-0.,0.,-0.],[np.inf,2.,-np.inf],[.3,.3,.3]]],dtype=np.float32)
        np.testing.assert_array_equal(rgb_min(edge),edge.min(axis=2))
        np.testing.assert_array_equal(rgb_max(edge),edge.max(axis=2))
        np.testing.assert_array_equal(rgb_span(edge),np.ptp(edge,axis=2))

    def test_bounded_worker_selection(self):
        with patch('render_runtime.cpu_capacity',return_value=8), patch('render_runtime.available_memory',return_value=8<<30), patch.dict(os.environ,{'VAN_RENDER_WORKERS':'4','VAN_NUMERIC_THREADS':'1'}):
            self.assertEqual(worker_count((3286,7120),192),3)
            self.assertEqual(worker_count((4747,7120),192),1)
            self.assertEqual(worker_count((3286,7120),24),1)
            self.assertEqual(worker_count((3286,7120),192,eligible=False),1)
        with patch('render_runtime.cpu_capacity',return_value=8),patch('render_runtime.available_memory',return_value=256<<20),patch.dict(os.environ,{'VAN_RENDER_WORKERS':'4'}):
            self.assertEqual(worker_count((3286,7120),192),1)
        with patch('render_runtime.cpu_capacity',return_value=1),patch.dict(os.environ,{'VAN_RENDER_WORKERS':'4'}):
            self.assertEqual(worker_count((1860,4032),192),1)

    def test_independent_row_bands_byte_exact(self):
        h,w=417,137
        y,x=np.mgrid[:h,:w]
        a=np.stack([(x*3+y)%246+4,(x+y*5)%246+4,(x*7+y*2)%246+4],2).astype(np.uint8)
        im=Image.fromarray(a)
        for recipe in ('film_grit','canon_portrait','positive','gr_night','hdrtone','mono'):
            for finish in (False,True):
                if finish and recipe not in ('film_grit','canon_portrait','gr_night'):
                    continue
                opts=dict(faces=((24,20,81,112),),skin_hints=((.13,.14,.88,.93),),rich=True,finish=finish)
                with self.subTest(recipe=recipe,finish=finish):
                    with patch.dict(os.environ,{'VAN_RENDER_WORKERS':'1','VAN_NUMERIC_THREADS':'1'}):
                        expected=grade(im,recipe,**opts)
                    with patch.dict(os.environ,{'VAN_RENDER_WORKERS':'2','VAN_NUMERIC_THREADS':'1'}),patch('render_runtime.cpu_capacity',return_value=2),patch('render_runtime.available_memory',return_value=8<<30):
                        actual=grade(im,recipe,**opts)
                    self.assertEqual(actual.tobytes(),expected.tobytes())

    def test_historical_and_narrow_remain_serial(self):
        im=Image.new('RGB',(320,280),(121,148,179))
        with patch.dict(os.environ,{'VAN_RENDER_WORKERS':'1'}):
            old=grade(im,'positive',legacy=True,faces=())
        with patch.dict(os.environ,{'VAN_RENDER_WORKERS':'4'}):
            self.assertEqual(old.tobytes(),grade(im,'positive',legacy=True,faces=()).tobytes())
            with narrow_bands(True):
                self.assertEqual(worker_count(im.size,24),1)

    def test_guided_mask_and_silhouette_lock_exact(self):
        try:
            from native_runtime import opencv
            cv2=opencv()
            guide_filter=cv2.ximgproc.guidedFilter
        except (ImportError,AttributeError):
            self.skipTest('verified OpenCV guide unavailable')
        im=Image.new('RGB',(1640,1050),(53,84,161))
        ImageDraw.Draw(im).polygon(((12,640),(900,44),(1500,108),(1555,970)),fill=(175,124,77))
        # Solid body, weak islands, fractional cut across tile boundaries, hole.
        mask=Image.new('L',im.size)
        d=ImageDraw.Draw(mask)
        d.rectangle((215,92,1413,922),fill=255)
        d.rectangle((300,525,1130,723),fill=155)
        d.rectangle((427,580,910,652),fill=0)
        d.ellipse((31,7,225,331),fill=82)
        d.ellipse((1455,701,1615,1016),fill=112)
        d.rectangle((0,31,30,61),fill=34)
        mask.info['review']=True
        expected,old_calls=old_refine(im,mask,guide_filter)
        with patch(__name__+'.old_refine',wraps=old_refine):
            calls=[]
            def guide(*a):
                calls.append(a[1].shape)
                return guide_filter(*a)
            refined=_native_refine(im,mask,guide)
            full_calls=len(calls);calls.clear()
            lock=_native_refine(im,mask,guide,bounds_only=True)
            bbox_calls=len(calls)
        self.assertEqual(refined.tobytes(),expected.tobytes())
        self.assertEqual(lock.box,expected.point(lambda x:255 if x>=96 else 0).getbbox())
        self.assertTrue(lock.review)
        self.assertLessEqual(full_calls,old_calls)
        self.assertLess(bbox_calls,old_calls)
        # Flat mask without both endpoints follows its original error path.
        with self.assertRaises(ValueError):
            _native_refine(im,Image.new('L',im.size,80),guide_filter,bounds_only=True)

if __name__=='__main__':
    unittest.main()
