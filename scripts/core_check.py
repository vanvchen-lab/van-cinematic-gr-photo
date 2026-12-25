"""Required local grading capabilities only; never import or run detector SDKs."""
from pathlib import Path
import io
import sys


def required_pins():
    pins={}
    requirements=Path(__file__).resolve().parents[1]/'requirements.txt'
    for raw in requirements.read_text(encoding='utf-8').splitlines():
        pin,_,marker=raw.partition('#')
        if marker.strip()=='optional-heif':
            continue
        if '==' in pin:
            name,version=pin.strip().split('==',1)
            pins[name.lower()]=version
    if set(pins)!={'pillow','numpy'}:
        raise ValueError('Core check and core dependency pins disagree')
    return pins


def probe():
    # Import required libraries in the target interpreter. -I/B is used by
    # setup; do not accidentally inherit project user-site packages.
    import numpy as np
    import PIL
    from PIL import Image, ImageCms, ImageFont, features
    pins=required_pins()
    for name,actual in (('pillow',PIL.__version__),('numpy',np.__version__)):
        if actual!=pins[name]:
            raise ValueError(f'{name}={actual} (requires {pins[name]})')
    if not features.check('littlecms2'):
        raise ValueError('LittleCMS (ICC colour conversion) is required')
    if not features.check('freetype2'):
        raise ValueError('FreeType (font/preview support) is required')
    # Verify actual native functionality, not just advertised feature flags.
    profile=ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB'))
    source=Image.new('RGB',(12,8),(40,70,90))
    converted=ImageCms.profileToProfile(source,profile,profile,outputMode='RGB')
    if converted.size!=source.size or converted.mode!='RGB':
        raise ValueError('ICC conversion failed')
    font=ImageFont.load_default(size=12)
    if font.getbbox('A')[2]<=0:
        raise ValueError('FreeType glyph rendering failed')
    for kind in ('PNG','JPEG'):
        stream=io.BytesIO()
        converted.save(stream,format=kind,icc_profile=profile.tobytes())
        stream.seek(0)
        with Image.open(stream) as image:
            image.load()
            array=np.asarray(image,dtype=np.int16)
            if (image.format!=kind or image.mode!='RGB' or array.shape!=(8,12,3)
                    or int(np.max(np.abs(array-np.array([40,70,90]))))>3
                    or not image.info.get('icc_profile')):
                raise ValueError(f'{kind} / NumPy / ICC round-trip failed')
    # Use the actual optional HEIF registration/status path without requiring
    # the codec or importing the full photo/vision stack. Isolated -I removes
    # the script folder from sys.path, so add only this trusted sibling path.
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from photo_input import codec_status
    print('HEIF/HEIC',codec_status())
    print(f'Core runtime PASS Pillow {PIL.__version__}, NumPy {np.__version__}, '
          'CMS True, FreeType True, PNG/JPEG ICC round-trip OK')


def main():
    try:
        probe()
    except (ImportError,OSError,RuntimeError,ValueError,AttributeError,TypeError) as exc:
        print('Core runtime FAIL:',exc,file=sys.stderr)
        return 2
    return 0


if __name__=='__main__':
    raise SystemExit(main())
