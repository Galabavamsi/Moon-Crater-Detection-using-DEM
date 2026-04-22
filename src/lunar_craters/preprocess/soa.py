"""Slope-of-aspect (SOA) — the paper's primary rim cue.

Algorithm (Zhou et al., 2018, eqs. 3-5 and section 2.1):

1.  Compute ``aspect_obv`` from the original DEM.
2.  Compute the spatial gradient of *aspect* with the same Horn 3x3 stencil
    used for elevation, **but** using a *circular* angular subtraction so
    the 0/360 wrap does not introduce phantom rims.
3.  ``SOA = arctan(sqrt(fx^2 + fy^2)) * 180/pi``.
4.  Repeat steps 1-3 on the *reverse* DEM (``H - DEM`` with ``H = max(DEM)``)
    to cancel the bias on north-facing slopes.
5.  Fuse with the per-pixel minimum (paper's Eq. 6, equivalent to
    ``((s1 + s2) - |s1 - s2|) / 2``).

The output magnitude is dimensionally a "rate of aspect change" passed
through ``arctan``; thresholds (e.g. ``6.15`` for highland, ``3.02`` for
mare) are calibrated empirically against this value.
"""
from __future__ import annotations

from typing import Any

import numpy as np

from ..gpu.backend import array_backend
from .aspect import NODATA_ASPECT, compute_aspect


def reverse_dem(dem: Any) -> Any:
    """Return ``H - dem`` where ``H`` is the per-ROI maximum elevation.

    The reverse DEM swaps "convex up" for "convex down", flipping the bias
    that the SOA formula has on north-facing slopes (see paper Fig. 4).
    """
    xp = array_backend(dem).xp
    finite = xp.isfinite(dem)
    if bool(finite.any()):
        H = float(xp.max(dem[finite]))
    else:
        H = 0.0
    return (H - dem).astype(dem.dtype, copy=False)


def circular_difference(a: Any, b: Any) -> Any:
    """Smallest signed angular difference ``a - b``, wrapped to ``[-180, 180]``.

    Cells where either operand is the NODATA sentinel (``-1``) propagate to
    ``0`` so they do not contribute spurious gradient magnitude downstream.
    """
    xp = array_backend(a).xp
    valid = (a >= 0) & (b >= 0)
    diff = (a - b + 180.0) % 360.0 - 180.0
    return xp.where(valid, diff, 0.0).astype(xp.float32, copy=False)


def soa_from_aspect(aspect: Any, gx: float, gy: float) -> Any:
    """Compute the slope-of-aspect raster from an aspect raster.

    Parameters
    ----------
    aspect
        Aspect raster in ``[0, 360)``, with the sentinel ``-1`` at invalid
        cells (typically the 1-pixel border returned by
        :func:`compute_aspect`).
    gx, gy
        Grid spacing east-west and north-south, in metres.

    Returns
    -------
    np.ndarray
        SOA raster in degrees, same shape as ``aspect``; the 1-pixel border
        is set to ``0``.
    """
    if aspect.ndim != 2:
        raise ValueError("aspect must be 2-D")
    xp = array_backend(aspect).xp
    a = aspect.astype(xp.float32, copy=False)

    # Horn-style gradient on the *aspect* raster, using circular subtraction.
    fx = (
        circular_difference(a[:-2, 2:], a[:-2, :-2])
        + 2.0 * circular_difference(a[1:-1, 2:], a[1:-1, :-2])
        + circular_difference(a[2:, 2:], a[2:, :-2])
    ) / xp.float32(8.0 * gx)

    fy = (
        circular_difference(a[:-2, :-2], a[2:, :-2])
        + 2.0 * circular_difference(a[:-2, 1:-1], a[2:, 1:-1])
        + circular_difference(a[:-2, 2:], a[2:, 2:])
    ) / xp.float32(8.0 * gy)

    mag = xp.hypot(fx, fy)
    soa_inner = xp.degrees(xp.arctan(mag)).astype(xp.float32, copy=False)

    out = xp.zeros_like(a, dtype=xp.float32)
    out[1:-1, 1:-1] = soa_inner

    # Wherever the central cell of the stencil had no aspect, blank the SOA.
    out[a == NODATA_ASPECT] = 0.0
    return out


def compute_soa(dem: Any, gx: float, gy: float) -> Any:
    """Convenience: aspect + SOA for the obverse DEM in one call."""
    aspect = compute_aspect(dem, gx, gy)
    return soa_from_aspect(aspect, gx, gy)


def compute_soa_pair(
    dem: Any, gx: float, gy: float
) -> tuple[Any, Any, Any, Any]:
    """Run the full obverse + reverse SOA pipeline.

    Returns
    -------
    aspect_obv, soa_obv, soa_rev, soa_corrected
        All four rasters as float32 of the same shape as ``dem``.
        ``soa_corrected = min(soa_obv, soa_rev)`` per the paper's Eq. 6.
    """
    xp = array_backend(dem).xp
    aspect_obv = compute_aspect(dem, gx, gy)
    soa_obv = soa_from_aspect(aspect_obv, gx, gy)

    dem_rev = reverse_dem(dem)
    aspect_rev = compute_aspect(dem_rev, gx, gy)
    soa_rev = soa_from_aspect(aspect_rev, gx, gy)

    soa_corr = xp.minimum(soa_obv, soa_rev).astype(xp.float32, copy=False)
    return aspect_obv, soa_obv, soa_rev, soa_corr
