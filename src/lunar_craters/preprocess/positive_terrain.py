"""Positive-terrain mask (paper section 2.2).

The paper defines positive terrain as the region where the original DEM is
**higher than** the mean-smoothed DEM by more than a threshold:

    R(x, y) = DEM(x, y) - DEM_smooth(x, y)
    P(x, y) = (R(x, y) >= tau_pt)

Crater rims, central peaks, and other locally convex features are positive;
basin floors, crater interiors, and other concave features are negative.

The sign convention is locked: we always compute ``DEM - smoothed`` and
keep the **positive** side.  Recalibration may change ``tau_pt`` but never
the sign — see DECISIONS.md #0011.

Units of ``tau_pt`` follow the units of ``dem``.  Our pipeline converts the
SLDEM2015 product from kilometres to metres in the I/O layer, so the
paper's published thresholds (``0.91`` highland, ``0.76`` mare) are
interpreted as **metres** directly.
"""
from __future__ import annotations

from typing import Any

from ..gpu.backend import array_backend
from .smoothing import mean_smooth


def compute_positive_terrain(
    dem: Any,
    threshold: float | None = None,
    *,
    window: int = 3,
) -> tuple[Any, Any]:
    """Return ``(R, mask)`` where ``R = DEM - smooth(DEM)`` and ``mask = R >= threshold``.

    Parameters
    ----------
    dem
        Input elevation raster (any unit; ``threshold`` must match).
    threshold
        Cutoff for the binary mask.  When ``None``, only the continuous
        difference ``R`` is returned and ``mask`` is an all-False array.
    window
        Smoothing window (default 3 = paper).
    """
    if dem.ndim != 2:
        raise ValueError("dem must be 2-D")
    xp = array_backend(dem).xp
    smoothed = mean_smooth(dem, window=window)
    diff = (dem.astype(xp.float32, copy=False) - smoothed).astype(xp.float32, copy=False)
    if threshold is None:
        mask = xp.zeros_like(diff, dtype=bool)
    else:
        mask = diff >= xp.float32(threshold)
    return diff, mask
