"""Read photographs by content; HEIC is optional and never silently transcoded."""
from contextlib import contextmanager, ExitStack
import io
from pathlib import Path
from PIL import Image
from safeguards import budget

try:
    import pillow_heif as _codec
    _codec.register_heif_opener()
except (ImportError, OSError, RuntimeError) as exc:
    _codec = None
    _codec_error = type(exc).__name__
else:
    _codec_error = None

PIN = "pillow-heif==0.22.0"
_MAX_FILE = 256 * 1024 * 1024  # native plugin buffers the compressed stream
_BRANDS = {b"heic",b"heix",b"hevc",b"hevx",b"heim",b"heis",b"hevm",b"hevs",b"mif1",b"msf1"}
_ERRORS = (OSError, RuntimeError, SyntaxError, EOFError, ValueError)


def codec_status():
    return f"pillow-heif {_codec.__version__}" if _codec else f"unavailable ({_codec_error}); JPEG/PNG still supported"


def _heif_type(prefix):
    if len(prefix)<12 or prefix[4:8]!=b"ftyp":
        return False
    size = int.from_bytes(prefix[:4],"big")
    brands = {prefix[8:12]} | {prefix[i:i+4] for i in range(16,min(len(prefix),size)-3,4)}
    # AVIF/AVIS also commonly advertises mif1; leave it to the ordinary loader.
    return not brands.intersection((b"avif",b"avis")) and bool(brands & _BRANDS)


def _open_heif(stream, stack):
    try:
        return stack.enter_context(Image.open(stream, formats=("HEIF",)))
    except Image.UnidentifiedImageError:
        # Image.open hides plugin parse error messages behind UnidentifiedImageError.
        # Query the public HEIF reader only after failure to get the true reason.
        stream.seek(0)
        try:
            _codec.open_heif(stream)
        except _ERRORS as exc:
            reason = str(exc)
            if ("Maximum number of child boxes" not in reason or "'ipco' box" not in reason):
                raise ValueError("HEIF/HEIC decode failed (damaged or unsupported input): "+reason) from exc
            from heif_properties import compact_grid_properties, MAX_REPACK_BYTES
            stream.seek(0)
            original = stream.read(MAX_REPACK_BYTES+1)
            mapped = stack.enter_context(io.BytesIO(compact_grid_properties(original)))
            return stack.enter_context(Image.open(mapped,formats=("HEIF",)))
        raise ValueError("HEIF/HEIC image is not supported by the registered Pillow decoder")


@contextmanager
def open_photo(path, *, header_only=False):
    """Primary photograph only, leaving native container/EXIF handling to the codec.

    Non-HEIF retains the original Pillow path. A failed HEIF read is an explicit
    input error; a malformed/unsupported file never becomes a placeholder.
    """
    with ExitStack() as stack:
        stream = stack.enter_context(Path(path).open("rb"))
        heif = _heif_type(stream.read(256))
        stream.seek(0)
        if not heif:
            try:
                raw = stack.enter_context(Image.open(stream))
            except Image.UnidentifiedImageError as exc:
                if Path(path).suffix.lower() in (".heic",".heif",".hif"):
                    raise ValueError("HEIF/HEIC invalid header: damaged or unsupported file") from exc
                raise
        else:
            if _codec is None:
                raise ValueError(f"HEIF/HEIC decoder unavailable ({_codec_error}); install {PIN} in this environment or rerun setup. JPEG/PNG still work.")
            if stream.seek(0,2)>_MAX_FILE:
                raise ValueError("HEIF/HEIC compressed input exceeds 256 MiB limit")
            stream.seek(0)
            try:
                raw = _open_heif(stream,stack)
                original = raw.info.get("original_orientation")
                if original in (2,3,4,5,6,7,8) and raw.getexif().get(274)==1:
                    from heif_properties import primary_has_transform
                    if not primary_has_transform(stream):
                        # The plugin always resets EXIF. Restore it ONLY when
                        # libheif has not already applied container orientation.
                        raw.getexif()[274] = original
                        raw.info["exif"] = raw.getexif().tobytes()
                budget(raw.size)  # before pixel decode, including compatibility path
                if not header_only:
                    raw.load()
                    budget(raw.size)
            except _ERRORS as exc:
                raise ValueError(f"HEIF/HEIC cannot be decoded: {exc}") from exc
        yield raw
