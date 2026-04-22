"""Mean-smoothing of a DEM (paper section 2.2, first step).

The paper specifies a 3x3 neighborhood mean filter:

    DEM_smooth(x, y) = (1/9) * sum_{(dx,dy) in 3x3 window} DEM(x+dx, y+dy)

We expose a configurable window size so that calibration sweeps can
explore the impact of smoothing kernel size.  The default ``window=3``
matches the paper exactly.

Implementation note
-------------------

``scipy.ndimage.uniform_filter`` is separable and far faster than a naive
2-D convolution.  Boundary handling uses ``mode='reflect'`` to avoid the
1-pixel border darkening that ``mode='constant'`` (zero-padding) would
introduce on non-zero DEMs.
"""
from __future__ import annotations

from typing import Any

from ..gpu.backend import array_backend


def mean_smooth(dem: Any, window: int = 3) -> Any:
    """Return a mean-smoothed copy of ``dem``.

    Parameters
    ----------
    dem
        2-D elevation raster.
    window
        Square window size (must be odd and >= 1).  ``3`` matches the paper.

    Returns
    -------
    np.ndarray
        Float32 raster of the same shape, mean-filtered with reflect padding.
    """
    if window < 1 or window % 2 == 0:
        raise ValueError(f"window must be a positive odd integer, got {window}")
    if dem.ndim != 2:
        raise ValueError("dem must be 2-D")
    backend = array_backend(dem)
    xp, ndi = backend.xp, backend.ndi
    return ndi.uniform_filter(
        dem.astype(xp.float32, copy=False),
        size=window,
        mode="reflect",
    ).astype(xp.float32, copy=False)
