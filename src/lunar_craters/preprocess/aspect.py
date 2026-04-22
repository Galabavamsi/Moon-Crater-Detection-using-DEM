"""Aspect (compass bearing of steepest descent) from a DEM.

Implements the Horn (1981) 3x3 weighted gradient stencil that ArcGIS uses.
The output is in **degrees, [0, 360)**, with 0 = north, increasing clockwise.

Aspect convention (matches Zhou et al. 2018 and ArcGIS):

* The aspect points in the direction the slope faces (i.e. the horizontal
  component of the surface normal, equivalently the steepest-descent
  bearing).
* Flat cells (zero gradient) are encoded as the sentinel value ``-1``.
* The 1-pixel border of the output is also set to ``-1`` because the 3x3
  stencil is undefined there.

Notes on grid spacing
---------------------

The Horn stencil divides by ``8 * g`` where ``g`` is the cell size in
metres.  On an equirectangular lunar projection ``g`` differs in the
east-west and north-south directions and varies with latitude.  The
:func:`compute_aspect` function therefore takes ``gx`` and ``gy``
separately; for small ROIs the caller can pass a single representative
midpoint value via :func:`grid_spacing_for_roi`.
"""
from __future__ import annotations

from typing import Any

import numpy as np

from ..gpu.backend import array_backend

NODATA_ASPECT = np.float32(-1.0)


def compute_aspect(
    dem: Any,
    gx: float,
    gy: float,
    *,
    flat_atol: float = 0.0,
) -> Any:
    """Return the aspect raster for ``dem``.

    Parameters
    ----------
    dem
        2-D array of elevations (any unit; the aspect is invariant under a
        constant rescale).  Row 0 is assumed to be the *northernmost* row.
    gx, gy
        Grid spacing east-west and north-south, in the same length unit.
        The aspect formula divides gradients by these values.
    flat_atol
        Cells whose total gradient magnitude is ``<= flat_atol`` are tagged
        as flat (sentinel ``-1``).  Default ``0.0`` keeps only mathematically
        zero cells; bump up if you want to suppress noise near a true plain.

    Returns
    -------
    np.ndarray
        Float32 raster of the same shape as ``dem`` with values in
        ``[0, 360)`` for valid cells and ``-1`` for the border / flat cells.
    """
    if dem.ndim != 2:
        raise ValueError("dem must be 2-D")
    xp = array_backend(dem).xp
    z = dem.astype(xp.float32, copy=False)

    out = xp.full(z.shape, NODATA_ASPECT, dtype=xp.float32)

    # 3x3 Horn stencil on the interior.  Slices below correspond to:
    #   z[i-1,j-1]  z[i-1,j]  z[i-1,j+1]   = z[:-2, :-2]  z[:-2, 1:-1]  z[:-2, 2:]
    #   z[i  ,j-1]  z[i  ,j]  z[i  ,j+1]   = z[1:-1,:-2]  z[1:-1,1:-1]  z[1:-1,2:]
    #   z[i+1,j-1]  z[i+1,j]  z[i+1,j+1]   = z[2:, :-2]   z[2:, 1:-1]   z[2:, 2:]
    #
    # dz/dx (east positive): (east column - west column) / (8 gx)
    dzdx = (
        (z[:-2, 2:] - z[:-2, :-2])
        + 2.0 * (z[1:-1, 2:] - z[1:-1, :-2])
        + (z[2:, 2:] - z[2:, :-2])
    ) / xp.float32(8.0 * gx)

    # dz/dy (north positive): row 0 is north so north - south = z[i-1] - z[i+1]
    dzdy = (
        (z[:-2, :-2] - z[2:, :-2])
        + 2.0 * (z[:-2, 1:-1] - z[2:, 1:-1])
        + (z[:-2, 2:] - z[2:, 2:])
    ) / xp.float32(8.0 * gy)

    # Compass bearing of steepest *descent*: descent direction = -gradient.
    # Compass bearing measured clockwise from north uses
    #   bearing = atan2(east-component, north-component)
    bearing_rad = xp.arctan2(-dzdx, -dzdy)
    bearing_deg = xp.degrees(bearing_rad)
    bearing_deg = xp.where(bearing_deg < 0, bearing_deg + 360.0, bearing_deg)

    if flat_atol > 0.0:
        flat = (xp.abs(dzdx) + xp.abs(dzdy)) <= flat_atol
    else:
        flat = (dzdx == 0) & (dzdy == 0)
    bearing_deg = xp.where(flat, NODATA_ASPECT, bearing_deg)

    out[1:-1, 1:-1] = bearing_deg.astype(xp.float32, copy=False)
    return out


def grid_spacing_for_roi(
    body_radius_km: float,
    map_resolution_ppd: float,
    center_latitude_deg: float,
) -> tuple[float, float]:
    """Return ``(gx_m, gy_m)`` representative for a small ROI.

    Uses the simple-cylindrical formulas:

        gy = R * pi / (180 * ppd)                   (constant)
        gx = R * cos(center_lat) * pi / (180 * ppd) (latitude-dependent)

    For larger ROIs you should compute aspect/SOA per-row instead, but for
    the Mare Serenitatis (15 deg lat span) the cos-error is < 8% and a
    single midpoint value is acceptable as a baseline (see DECISIONS.md
    for the recalibration plan).
    """
    r_m = body_radius_km * 1000.0
    d_phi = np.pi / (180.0 * map_resolution_ppd)
    gy = r_m * d_phi
    gx = r_m * float(np.cos(np.deg2rad(center_latitude_deg))) * d_phi
    return float(gx), float(gy)
