"""Spatial print effects scale with content, not source size or tile boundaries."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")

import unittest
import numpy as np
from PIL import Image, ImageDraw
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from grading import grade, grain_field, film_grain_field
from recipes import RECIPES
from safeguards import narrow_bands
from spatial_effects import (grain_scale_for_size, film_spatial_compensation,
                             general_spatial_compensation, detail_radius, clarity_window, median_luma_u8)

WIDTHS=(913,1320,1860,3286)
LUMA=np.float32([.213,.715,.072])


def rms(x):
    return float(np.asarray(x).std())


def autocorrelation_length(x):
    x=x-float(x.mean())
    v=float((x*x).mean())
    first=[]
    for k in range(1,18):
        c=.5*float((x[:,k:]*x[:,:-k]).mean()+(x[k:]*x[:-k]).mean())/v
        if c < .025:
            break
        first.append(c)
    return .5+sum(first)


def phone(field, width):
    h=max(1,round(field.shape[0]*width/field.shape[1]))
    return np.asarray(Image.fromarray(field.astype(np.float32)).resize((width,h),Image.Resampling.LANCZOS))


def print_field(recipe,width,height):
    scale=grain_scale_for_size((width,height))
    r=RECIPES[recipe]
    result=[]
    for y in range(0,height,47):
        end=min(y+47,height)
        if recipe=="film_grit":
            value=film_grain_field(width,y,end,7,r["cluster"],long_edge=max(width,height),light=.34,scale=scale)@LUMA
            result.append(value*film_spatial_compensation(scale))
        else:
            result.append(grain_field(width,y,end,7,r["cluster"],scale=scale)*general_spatial_compensation(scale))
    return np.concatenate(result)


class SpatialResolutionTests(unittest.TestCase):
    def test_width_is_effective_content_not_portrait_long_edge(self):
        self.assertAlmostEqual(grain_scale_for_size((1590,597)),1.)
        self.assertAlmostEqual(grain_scale_for_size((1590,2860)),1.)
        for w in WIDTHS:
            self.assertAlmostEqual(grain_scale_for_size((w,800)),w/1590)
            self.assertGreater(detail_radius(.85,w),0)
        self.assertEqual([clarity_window(x) for x in WIDTHS],[3,3,3,5])
        self.assertLess(detail_radius(1.,913),1.)
        self.assertGreater(detail_radius(1.,3286),2.)
        self.assertEqual(RECIPES["film_grit"]["grain"],.84)
        self.assertEqual(RECIPES["film_grit"]["cluster"],.76)

    def test_resolution_invariant_phone_texture(self):
        for recipe in ("film_grit","positive","softmono"):
            with self.subTest(recipe=recipe):
                mobile={640:[],913:[]}
                ac=[]
                for w in WIDTHS:
                    # Long panorama strip with enough rows for robust grain
                    # estimates, without rendering four enormous photos here.
                    f=print_field(recipe,w,max(160,round(w/9)))
                    ac.append(autocorrelation_length(f)/w)
                    for target,values in mobile.items():
                        view=phone(f,target)
                        values.append((rms(view),autocorrelation_length(view)))
                self.assertLess(max(ac)/min(ac),1.7)
                for target,values in mobile.items():
                    energies=[v[0] for v in values]
                    scales=[v[1] for v in values]
                    self.assertGreater(min(energies),.40,(target,values))
                    self.assertLess(max(energies)/min(energies),1.35,(target,values))
                    self.assertLess(max(scales)/min(scales),1.42,(target,values))

    def test_absolute_coordinates_across_bands(self):
        width=1327
        scale=grain_scale_for_size((width,2600))
        for key in ("film_grit","positive"):
            def read(a,b):
                if key=="film_grit":
                    guard=np.full((b-a,width),.65,np.float32)
                    return film_grain_field(width,a,b,7,.76,long_edge=2600,
                                            guard=guard,light=.35,scale=scale)
                return grain_field(width,a,b,7,.36,scale=scale)
            np.testing.assert_array_equal(read(7,128),np.concatenate((read(7,42),read(42,81),read(81,128))))

    def test_exact_luminance_median_avoids_resolution_phase_aliasing(self):
        for shape in ((1,1),(7,14),(97,139),(131,1320),(7,32768)):
            q=np.random.default_rng(47).integers(0,256,shape,dtype=np.uint8)
            self.assertEqual(median_luma_u8(q),float(np.median(q)))
        legacy,exact=[],[]
        for width in WIDTHS:
            # 165 normalized cycles. At width 1320 all legacy fixed
            # 8px samples lock to the dark trough, though the unchanged
            # 130-code grey patch should not shift its developed density.
            x=np.arange(width,dtype=np.float64)
            stripe=np.rint(85.-21.*np.cos(x*2*np.pi*165/width)).astype(np.uint8)
            light=np.tile(stripe,(96,1));light[-16:]=130
            self.assertEqual(median_luma_u8(light),float(np.median(light)))
            im=Image.fromarray(light).convert("RGB")
            opts=dict(faces=(),rich=False,grain_scale=0,vignette=0)
            with patch("grading.median_luma_u8",side_effect=lambda a:float(np.median(a[::8,::8]))):
                before=grade(im,"negative",**opts)
            after=grade(im,"negative",**opts)
            legacy.append(float(np.median(np.asarray(before)[-8:,:,0])))
            exact.append(float(np.median(np.asarray(after)[-8:,:,0])))
        self.assertGreaterEqual(max(legacy)-min(legacy),3.)
        self.assertLessEqual(max(exact)-min(exact),1.)

    def test_kernel_specific_cache_is_order_independent(self):
        # A preview can reuse source-derived masks, but a changed physical
        # kernel must not leak into Film Grit, which retains its old .85
        # microdetail path, nor into the explicit legacy GR Night path.
        w,h=242,64
        x,y=np.meshgrid(np.arange(w),np.arange(h))
        a=np.stack([54+7*(x%11),95+3*(y%21),118+5*(x%17)],2).astype("uint8")
        im=Image.fromarray(a)
        film=dict(faces=(),finish=True,grain_scale=0,vignette=0,rich=True)
        reference_film=grade(im,"film_grit",**film)
        reference_normal=grade(im,"canon_detail",**film)
        for order in (("canon_detail","film_grit"),("film_grit","canon_detail")):
            cache={}
            expected={"film_grit":reference_film,"canon_detail":reference_normal}
            for recipe in order:
                actual=grade(im,recipe,masks=cache,**film)
                self.assertEqual(actual.tobytes(),expected[recipe].tobytes())
            self.assertIn(("fine",.85),cache)
            self.assertIn(("fine",detail_radius(.85,w)),cache)
        gr=dict(faces=(),grain_scale=0,vignette=0)
        for order in ((False,True),(True,False)):
            cache={}
            for legacy in order:
                reference=grade(im,"gr_night",legacy=legacy,**gr)
                actual=grade(im,"gr_night",legacy=legacy,masks=cache,**gr)
                self.assertEqual(actual.tobytes(),reference.tobytes())
            self.assertIn(("night_rgb",1.),cache)
            self.assertIn(("night_rgb",detail_radius(1.,w,.75)),cache)

    def test_reviewed_watermark_draft_at_four_widths_and_fixed_small_glyph(self):
        from clean_overlay import white_strokes, prepare
        for w in WIDTHS:
            h=round(w*.25)
            base=Image.new("RGB",(w,h),(29,48,68))
            ImageDraw.Draw(base).rectangle((5,5,45,30),fill="white")
            raw=base.copy()
            truth=Image.new("L",raw.size)
            x,y=round(.72*w),round(.25*h); length=round(.09*w)
            thick=round(w*.012)
            ImageDraw.Draw(truth).line((x,y,x,y+length,x+length,y+length),fill=255,width=thick,joint="curve")
            raw.paste("white",mask=truth)
            pad=thick+4; rect=(x-pad,y-pad,x+length+pad,y+length+pad)
            draft=white_strokes(raw,[rect])
            q=np.asarray(draft)>0; t=np.asarray(truth)>0
            self.assertGreaterEqual(float(q[t].mean()),.97,(w,float(q[t].mean())))
            self.assertLessEqual(int((q&~t).sum()),max(1,int(.04*t.sum())))
            self.assertIsNone(draft.crop((0,0,rect[0],h)).getbbox())
            self.assertIsNone(draft.crop((rect[2],0,w,h)).getbbox())
            self.assertIsNone(draft.crop((rect[0],0,rect[2],rect[1])).getbbox())
            self.assertIsNone(draft.crop((rect[0],rect[3],rect[2],h)).getbbox())
            with self.assertRaisesRegex(ValueError,"overlaps"):
                white_strokes(raw,[rect],truth)
            # For 3286, even a deliberately bad candidate can't alter anything
            # outside the user-approved truth mask. Draft is never an approval.
            if w==3286:
                with TemporaryDirectory() as tmp:
                    root=Path(tmp); inp=root/"source.png"; mark=root/"reviewed.png"
                    fake=root/"candidate.png"; out=root/"clean.png"
                    raw.save(inp);truth.save(mark)
                    bad=base.copy();ImageDraw.Draw(bad).rectangle((0,0,120,h-1),fill="black")
                    bad.save(fake)
                    report=prepare(inp,mark,out,candidate=fake)
                    self.assertEqual(report["outside"],0)
                    with Image.open(out) as decoded:
                        self.assertEqual(decoded.tobytes(),base.tobytes())
        # Very small fixed-pixel overlays should not have their old masks
        # widened merely because the source dimensions are larger.
        drafts=[]
        for w in (913,3286):
            raw=Image.new("RGB",(w,80),(29,48,68))
            ImageDraw.Draw(raw).line((w-75,16,w-75,45,w-48,45),width=5,fill="white")
            rect=(w-90,5,w-30,65)
            drafts.append(white_strokes(raw,[rect]).crop(rect).tobytes())
        self.assertEqual(drafts[0],drafts[1])

    def test_new_dye_and_finish_do_not_break_strip_contract(self):
        y,x=np.mgrid[:97,:139]
        a=np.stack([90+(x%30),112+(y%45),159+(x%65)],2).astype("uint8")
        im=Image.fromarray(a)
        for recipe in ("film_grit","positive","canon_detail","gr_night"):
            opts=dict(faces=(),rich=True,finish=recipe!="film_grit",grain_scale=1)
            regular=grade(im,recipe,**opts)
            with narrow_bands(True):
                narrow=grade(im,recipe,**opts)
            np.testing.assert_array_equal(regular,narrow)
        # Non-colour selective masks bypass new grain entirely; white alpha
        # still means exact source pixels in the original mode.
        alpha=Image.new("L",im.size);alpha.paste(255,(11,17,83,75))
        out=grade(im,"selective",subject_mask=alpha,subject_original=True)
        self.assertEqual(out.crop((11,17,83,75)).tobytes(),im.crop((11,17,83,75)).tobytes())


if __name__=="__main__":
    unittest.main()
