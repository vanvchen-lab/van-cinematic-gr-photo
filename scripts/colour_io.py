import io
from PIL import ImageOps
from safeguards import budget


try:
    from PIL import ImageCms
except ImportError:
    ImageCms = None

try:
    SRGB = (
        ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")) if ImageCms else None
    )
except (ImportError, OSError):
    # Pillow may defer a native import failure until the first profile call.
    SRGB = None
SRGB_BYTES = SRGB.tobytes() if SRGB else None


class _ConversionError:
    @staticmethod
    def error(message):
        raise ValueError(message)


def working_rgb(raw, parser=_ConversionError):
    budget(raw.size)
    if not SRGB:
        parser.error("LittleCMS required for sRGB")
    if raw.mode.startswith("I") or raw.mode == "F":
        parser.error(
            "high depth grey requires explicit full-range conversion to 8-bit sRGB"
        )
    if raw.mode != "LAB" and (
        "A" in raw.getbands()
        or "a" in raw.getbands()
        or "transparency" in raw.info
        or raw.mode == "P"
    ):
        if raw.convert("RGBA").getchannel("A").getextrema() != (255, 255):
            parser.error("transparent pixels are unsupported")
    photo = ImageOps.exif_transpose(raw)
    budget(photo.size)
    profile = raw.info.get("icc_profile")
    if profile is None and "icc_profile" not in raw.info:
        rgb = photo.convert("RGB")
        rgb.info.clear()
        return rgb
    if not profile:
        parser.error("invalid empty ICC profile")
    try:
        src = ImageCms.ImageCmsProfile(io.BytesIO(profile))
        if photo.mode in ("P", "RGBA", "RGBX"):
            photo = photo.convert("RGB")
        rgb = ImageCms.profileToProfile(photo, src, SRGB, outputMode="RGB")
        rgb.info.clear()
        return rgb
    except (ImageCms.PyCMSError, OSError, ValueError) as exc:
        parser.error(f"cannot convert embedded ICC to sRGB: {exc}")


def check_alignment_metadata(image):
    """Control images are pixel coordinates in the already corrected photo."""
    if image.getexif().get(274,1)!=1:
        raise ValueError("mask or depth orientation must match corrected pixels (EXIF 1)")
    if getattr(image,"is_animated",False) or "transparency" in image.info:
        raise ValueError("mask or depth requires a single opaque grayscale frame")
