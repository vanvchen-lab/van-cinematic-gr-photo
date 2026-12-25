"""HEIF input parity, safe duplicate-grid handling and optional installation."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")

import hashlib
import importlib.util
import io
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageCms, ImageOps

import photo_input
from colour_io import working_rgb, SRGB, SRGB_BYTES
from heif_properties import compact_grid_properties, _boxes, _associations

ROOT = Path(__file__).resolve().parents[1]


def box(kind, data=b""):
    return struct.pack(">I4s",len(data)+8,kind)+data


def grid(*, version=0, wide=True, index=121, unknown=False):
    # The first/last spatial properties differ. Essential bits and property
    # order must survive, including a legal unassigned (0) reference.
    types = [box(b"ispe",b"012345678901")] + [box(b"hvcC",b"config")]*119 + [box(b"ispe",b"012345678902")]
    w = 2 if wide else 1
    use = [1, 55 | (1 << (8*w-1)), index, 0]
    ipma = box(b"ipma",bytes((version,0,0,int(wide)))+struct.pack(">I",1)+
               (12).to_bytes((2,4)[version],"big")+bytes((len(use),))+
               b"".join(x.to_bytes(w,"big") for x in use))
    iprp=box(b"iprp",box(b"ipco",b"".join(types))+ipma+ipma)
    meta=box(b"meta",bytes(4)+box(b"hdlr")+box(b"pitm")+box(b"iloc")+box(b"iinf")+
             iprp+(box(b"xxxx") if unknown else b"")+box(b"idat",b"unchanged-grid"))
    return box(b"ftyp",b"heic"+bytes(4)+b"mif1")+meta+box(b"mdat",b"pixels stay untouched")


class ContainerTests(unittest.TestCase):
    def test_bounded_grid_remap(self):
        for version in (0,1):
            for wide in (False,True):
                before=grid(version=version,wide=wide)
                after=compact_grid_properties(before)
                self.assertEqual(len(after),len(before))
                top0=_boxes(before,0,len(before)); top=_boxes(after,0,len(after))
                self.assertEqual(top0,top)
                _,m0,m1=top[1]
                rawm,data=next((a,b) for k,a,b in _boxes(after,m0+12,m1) if k==b"iprp")
                props=_boxes(after,rawm+8,data)
                self.assertEqual([k for k,_,_ in props],[b"ipco",b"ipma",b"ipma"])
                _,b,e=props[0]
                self.assertEqual([t for t,_,_ in _boxes(after,b+8,e)],[b"ispe",b"hvcC",b"ispe"])
                for _,a,b in props[1:]:
                    refs=list(_associations(after,a,b))
                    self.assertEqual([(r[0],r[4]) for r in refs],[(12,1),(12,2),(12,3),(12,0)])
                    self.assertEqual([bool(r[3]) for r in refs],[False,True,False,False])
                for kind in (b"idat",b"mdat"):
                    pos=before.index(kind)
                    self.assertEqual(after[pos-4:],before[pos-4:])
    def test_rejects_unknown_and_invalid(self):
        for payload,why in [(grid(unknown=True),"unsupported meta"),(grid(index=127),"invalid property index"),
                            (grid()[:-1],"box size"),(grid().replace(b"hvcC",b"xxxx",1),"property type"),
                            (grid().replace(b"ipma",b"zzzz",1),"iprp layout")]:
            with self.assertRaisesRegex(ValueError,why):
                compact_grid_properties(payload)

    def test_header_brand_no_false_avif(self):
        self.assertTrue(photo_input._heif_type(box(b"ftyp",b"heic"+bytes(4)+b"mif1")))
        self.assertFalse(photo_input._heif_type(box(b"ftyp",b"avif"+bytes(4)+b"mif1")))
        self.assertFalse(photo_input._heif_type(box(b"ftyp",b"isom"+bytes(4)+b"mp42")))
        self.assertFalse(photo_input._heif_type(b"\xff\xd8\xff\xe0\x00\x10JFIF"))

    def test_missing_plugin_preserves_non_heif(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(photo_input,"_codec",None):
            p=Path(tmp)/"actual.jpg"
            p.write_bytes(box(b"ftyp",b"heic"+bytes(4)+b"mif1"))
            with self.assertRaisesRegex(ValueError,r"HEIF/HEIC decoder unavailable.*pillow-heif"):
                with photo_input.open_photo(p): pass
            Image.new("RGB",(8,11),(4,32,127)).save(p)
            with Image.open(p) as ordinary, photo_input.open_photo(p) as unchanged:
                self.assertEqual(working_rgb(ordinary).tobytes(),working_rgb(unchanged).tobytes())
            truncated=Path(tmp)/"damaged.heic";truncated.write_bytes(b"")
            with self.assertRaisesRegex(ValueError,"HEIF/HEIC invalid header"):
                with photo_input.open_photo(truncated): pass

    @unittest.skipUnless(photo_input._codec,"optional HEIF decoder not installed")
    def test_rejects_corrupt_content_despite_jpg_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"test.jpg";p.write_bytes(box(b"ftyp",b"heic"+bytes(4)+b"mif1")+b"truncated")
            with self.assertRaisesRegex(ValueError,"HEIF/HEIC.*damaged or unsupported"):
                with photo_input.open_photo(p): pass


def linear_icc():
    # A synthetic linear-TRC RGB profile in sRGB primaries. Applying it must
    # visibly differ from simply calling convert('RGB'). No external ICC needed.
    buf=bytearray(SRGB_BYTES)
    count=struct.unpack_from(">I",buf,128)[0]
    for pos in range(132,132+12*count,12):
        tag,offset,size=struct.unpack_from(">4sII",buf,pos)
        if tag in (b"rTRC",b"gTRC",b"bTRC"):
            val=b"curv"+bytes(4)+struct.pack(">IH",1,256)
            assert len(val)<=size
            buf[offset:offset+size]=val+bytes(size-len(val))
    return bytes(buf)


def quadrants():
    im=Image.new("RGB",(128,96))
    for col,xy in [((222,11,17),(0,0,64,48)),((10,211,18),(64,0,128,48)),
                   ((20,19,195),(0,48,64,96)),((116,119,121),(64,48,128,96))]:
        im.paste(col,xy)
    return im


def sample(im):
    w,h=im.size
    return [im.getpixel((x*w//4,y*h//4)) for y in (1,3) for x in (1,3)]


@unittest.skipUnless(photo_input._codec and photo_input._codec.libheif_info().get("HEIF"),"requires optional HEIF codec with encoder for synthetic fixtures")
class PixelTests(unittest.TestCase):
    def test_exif_only_container_only_and_duplicate_rotation(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp); img=quadrants()
            for ori in (1,2,3,4,5,6,7,8):
                ex=Image.Exif();ex[274]=ori
                jpg=d/"reference.jpg";img.save(jpg,exif=ex,quality=100,subsampling=0)
                with Image.open(jpg) as ref: upright=ImageOps.exif_transpose(ref)
                # Pillow-heif writes EXIF-only with an Exif object; serialized
                # EXIF bytes make its encoder write BOTH EXIF and container transforms.
                for tag in (ex,ex.tobytes()):
                    p=d/"实际上是HEIF.jpg";img.save(p,format="HEIF",quality=100,exif=tag)
                    if ori==6:
                        self.assertEqual(b"irot" in p.read_bytes(), isinstance(tag,bytes))
                    with photo_input.open_photo(p) as source:
                        self.assertEqual(source.format,"HEIF")
                        got=working_rgb(source)
                    self.assertEqual(got.size,upright.size)
                    self.assertLessEqual(max(abs(a-b) for pa,pb in zip(sample(got),sample(upright)) for a,b in zip(pa,pb)),8)
                    with photo_input.open_photo(p,header_only=True) as raw:
                        w,h=raw.size
                        if raw.getexif().get(274) in (5,6,7,8):w,h=h,w
                        self.assertEqual((w,h),upright.size)
            # Absence of EXIF leaves native container-transformed pixels untouched.
            ex=Image.Exif();ex[274]=6
            p=d/"container-only.heic"
            img.save(p,format="HEIF",quality=100,exif=ex.tobytes())
            data=p.read_bytes()
            needle=ex.tobytes()[6:]
            self.assertEqual(data.count(needle),1)
            neutral=Image.Exif();neutral[274]=1
            p.write_bytes(data.replace(needle,neutral.tobytes()[6:]))
            with photo_input.open_photo(p) as raw:
                got=working_rgb(raw)
            self.assertEqual(got.size,(96,128))
            self.assertGreater(got.getpixel((84,14))[0],190)
    def test_real_embedded_icc_matches_lcms_not_noop(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);icc=linear_icc();p=d/"reference.jpg"
            quadrants().save(p,format="HEIF",quality=100,icc_profile=icc)
            with photo_input.open_photo(p) as raw:
                self.assertEqual(raw.info["icc_profile"],icc)
                decoded=raw.convert("RGB")
                got=working_rgb(raw)
                direct=ImageCms.profileToProfile(decoded,ImageCms.ImageCmsProfile(io.BytesIO(icc)),SRGB,outputMode="RGB")
                self.assertEqual(got.tobytes(),direct.tobytes())
                self.assertNotEqual(got.tobytes(),decoded.tobytes())
                png=d/"same-lossless-photo.png";decoded.save(png,icc_profile=icc)
            with photo_input.open_photo(png) as raw:
                self.assertEqual(got.tobytes(),working_rgb(raw).tobytes())
            self.assertNotIn("exif",got.info)
            self.assertNotIn("icc_profile",got.info)


class InstallerTests(unittest.TestCase):
    def test_optional_only_failure_does_not_abort_any_tier(self):
        spec=importlib.util.spec_from_file_location("van_heif_setup",ROOT/"setup_env.py")
        mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        for name in ("requirements.txt","requirements-full.txt","requirements-acceptance.txt"):
            calls=[]
            def attempt(cmd):
                calls.append(cmd)
                if "-r" in cmd:
                    staged=Path(cmd[-1]); self.assertEqual(staged.name,name)
                    core=(staged.parent/"requirements.txt").read_text()
                    self.assertNotIn(photo_input.PIN,core)
                    self.assertIn("Pillow==10.2.0",core)
                else:
                    self.assertIn(photo_input.PIN,cmd)
                    raise subprocess.CalledProcessError(1,cmd)
            with patch.object(mod,"run",side_effect=attempt),patch("sys.stderr",new_callable=io.StringIO) as err:
                mod.install_tier(Path("python"),ROOT/name)
                self.assertIn("JPEG/PNG remain usable",err.getvalue())
            self.assertEqual(len(calls),2)
        with patch.object(mod,"run",side_effect=subprocess.CalledProcessError(1,"pip")):
            with self.assertRaises(subprocess.CalledProcessError):
                mod.install_tier(Path("python"),ROOT/"requirements.txt")

if __name__=="__main__":
    unittest.main()
