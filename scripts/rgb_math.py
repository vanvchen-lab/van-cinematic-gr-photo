"""Exact three-channel reductions avoiding generic tiny-axis loops.

This is not a colour transform. Maximum/minimum/subtraction are the same
operations as NumPy's last-axis max/min/ptp on RGB triplets, but channel
views use vectorized elementwise ufuncs. Preserve dtype, NaN propagation,
and fallback semantics for a non-triplet input. No LUT/config changes.
"""
import numpy as np


def rgb_max(a):
    if a.ndim != 3 or a.shape[2] != 3:
        return np.max(a,axis=2)
    return np.maximum(np.maximum(a[...,0],a[...,1]),a[...,2])


def rgb_min(a):
    if a.ndim != 3 or a.shape[2] != 3:
        return np.min(a,axis=2)
    return np.minimum(np.minimum(a[...,0],a[...,1]),a[...,2])


def rgb_span(a):
    if a.ndim != 3 or a.shape[2] != 3:
        return np.ptp(a,axis=2)
    lo=np.minimum(np.minimum(a[...,0],a[...,1]),a[...,2])
    hi=np.maximum(np.maximum(a[...,0],a[...,1]),a[...,2])
    return hi-lo
