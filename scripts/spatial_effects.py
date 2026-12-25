"""Output-relative print texture; never used by the static LUT path.

Reference width is the *unrotated photographic content* width, not the
source sensor size, presentation bars, or long edge of a portrait. All
coordinates remain in the original output pixel grid. The sub-pixel
sampling floor avoids making handset previews textureless; caps bound
large-image support and are not a claim of exact scale beyond them.
"""
REFERENCE_WIDTH = 1590.


def grain_scale_for_size(size):
    return max(.35, min(4., size[0]/REFERENCE_WIDTH))


def film_sigmas(long_edge, scale):
    # Capture the old silver/dye character at the reference width and
    # same aspect ratio, then enlarge/shrink its actual spatial support.
    span = min(1.5, (long_edge/scale/6000.)**.52)
    return (max(.24, (.255+.095*span)*scale),
            max(.63, (.665+.535*span)*scale),
            max(.34, (.49+.22*span)*scale))


def _ease(x):
    t = max(0.,min(1.,x))
    return t*t*(3.-2.*t)


def film_spatial_compensation(scale):
    # Original 1:1 energy and the phone-size floor are reconciled against
    # on/off residuals after reducing all widths to a common 913px view.
    return .84+.16*_ease((scale-.35)/.65)


def general_spatial_compensation(scale):
    # The fine layer cannot be less than one sample. Limit its apparent
    # excess at low width, instead of over-amplifying the print.
    return .80+.20*_ease((scale-.35)/.48)


def detail_radius(base, width, floor=.65, ceiling=5.):
    """Spatial photographic microcontrast, independent from model kernels."""
    return min(ceiling,max(floor,base*width/REFERENCE_WIDTH))


def clarity_window(width):
    """Odd extrema window. Preserve 3 px at the reference, cover the
    same relative edge support at larger output widths. Bound morphology.
    """
    return 2*min(6,max(1,round(width/REFERENCE_WIDTH)))+1


def draft_stroke_windows(width, roi_size):
    """Reviewed source ROI sample scale, not the final delivery dimensions.
    Fixed-size small lettering keeps historical kernels. A caller may use
    enlarged candidates only locally where a thick bright core is present.
    Bound the worst-case neighborhood; very large marks need manual masks.
    """
    relative = max(1., min(3., width/REFERENCE_WIDTH, min(roi_size)/21.))
    def odd(base):
        return 2*int(round((base-1)*relative/2))+1
    return tuple(odd(n) for n in (21,3,5,7))


def median_luma_u8(light):
    """Exact histogram median; fixed 8px decimation can phase-lock to fabric.
    Bin in small row bands so NumPy never casts the full image to int64.
    Reproduce the mean of the two middle codes for even pixel counts.
    """
    import numpy as np
    if light.ndim != 2 or light.dtype != np.uint8 or not light.size:
        raise ValueError("expected a nonempty uint8 luminance plane")
    hist = np.zeros(256,dtype=np.int64)
    for y in range(0,light.shape[0],64):
        hist += np.bincount(light[y:y+64].ravel(),minlength=256)
    counts=np.cumsum(hist)
    low=np.searchsorted(counts,(light.size-1)//2,side="right")
    high=np.searchsorted(counts,light.size//2,side="right")
    return (float(low)+float(high))*.5
