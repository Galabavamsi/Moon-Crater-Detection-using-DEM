"""Per-component circle fitting + filtering -> crater catalog rows.

Reads the cleaned rim skeleton, walks each connected component, fits a
circle, applies the configured acceptance filters, and emits a row of the
crater catalog (one dict per surviving crater).  No I/O happens here — the
caller is responsible for serialising to CSV / GeoJSON / Parquet.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Iterable

import numpy as np

from .circle_fit import CircleFit, FitMethod, fit_circle
from .components import Component, arc_completeness


@dataclass
class CraterRow:
    """One crater catalog entry.

    All "lon"/"lat" values are degrees; "diameter_m" is metres on the
    reference sphere; "diameter_km" is the same quantity in kilometres.
    """

    crater_id: int
    label: int
    pixel_cy: float
    pixel_cx: float
    pixel_radius: float
    diameter_px: float
    diameter_m: float
    diameter_km: float
    center_lon: float
    center_lat: float
    n_points: int
    completeness: float
    residual_px: float
    fit_method: str

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class ExtractionConfig:
    """User-facing acceptance filters for a single ROI run."""

    min_diameter_km: float = 0.3
    max_diameter_km: float = 50.0
    min_arc_pixels: int = 8
    min_completeness: float = 0.30
    fit_residual_max: float = 0.25   # max RMS / radius ratio
    fit_method: FitMethod = "taubin"
    ransac_inlier_distance: float = 1.5
    ransac_iterations: int = 200


def extract_craters(
    components: Iterable[Component],
    *,
    config: ExtractionConfig,
    pixel_to_lonlat,
    meters_per_pixel: tuple[float, float],
    rng: np.random.Generator | None = None,
) -> list[CraterRow]:
    """Fit a circle to each component and keep the ones that survive filters.

    Parameters
    ----------
    components
        Iterable of :class:`~lunar_craters.detect.components.Component`.
    config
        Acceptance criteria and circle-fit configuration.
    pixel_to_lonlat
        Callable ``(row, col) -> (lon_deg, lat_deg)``.  Typically the
        ``rasterio`` transform wrapped via ``rasterio.transform.xy``.
    meters_per_pixel
        ``(m_per_pix_lat, m_per_pix_lon)`` tuple — used to convert the
        fitted pixel radius to physical metres. We average the two for the
        scalar diameter, which is correct to first order on a small ROI.
    rng
        Optional generator to make RANSAC reproducible.

    Returns
    -------
    list[CraterRow]
        Surviving craters, sorted by descending diameter.
    """
    m_lat, m_lon = meters_per_pixel
    m_pix_avg = 0.5 * (m_lat + m_lon)
    min_r_px = config.min_diameter_km * 1000.0 / (2.0 * m_pix_avg)
    max_r_px = config.max_diameter_km * 1000.0 / (2.0 * m_pix_avg)

    rows: list[CraterRow] = []
    next_id = 0
    rng = rng or np.random.default_rng(0)

    for comp in components:
        if comp.n_pixels < config.min_arc_pixels:
            continue
        try:
            if config.fit_method == "ransac":
                fit: CircleFit = fit_circle(
                    comp.points_xy,
                    method="ransac",
                    inlier_distance=config.ransac_inlier_distance,
                    n_iterations=config.ransac_iterations,
                    rng=rng,
                )
            else:
                fit = fit_circle(comp.points_xy, method=config.fit_method)
        except Exception:
            continue

        if not (np.isfinite(fit.cx) and np.isfinite(fit.cy) and np.isfinite(fit.radius)):
            continue
        if fit.radius < min_r_px or fit.radius > max_r_px:
            continue
        if fit.radius == 0.0 or (fit.residual / fit.radius) > config.fit_residual_max:
            continue
        completeness = arc_completeness(comp.points_xy, fit.cx, fit.cy)
        if completeness < config.min_completeness:
            continue

        # Pixel (col, row) -> (lon, lat) via the caller-supplied transform.
        # Note: components store (cols, rows); fits are in (x, y) = (col, row).
        lon, lat = pixel_to_lonlat(fit.cy, fit.cx)
        diameter_px = 2.0 * fit.radius
        diameter_m = diameter_px * m_pix_avg
        rows.append(
            CraterRow(
                crater_id=next_id,
                label=comp.label,
                pixel_cy=float(fit.cy),
                pixel_cx=float(fit.cx),
                pixel_radius=float(fit.radius),
                diameter_px=float(diameter_px),
                diameter_m=float(diameter_m),
                diameter_km=float(diameter_m / 1000.0),
                center_lon=float(lon),
                center_lat=float(lat),
                n_points=int(fit.n_points),
                completeness=float(completeness),
                residual_px=float(fit.residual),
                fit_method=str(fit.method),
            )
        )
        next_id += 1

    rows.sort(key=lambda r: r.diameter_km, reverse=True)
    # Re-issue contiguous ids by descending diameter for human-friendly browsing.
    for new_id, row in enumerate(rows):
        row.crater_id = new_id
    return rows
