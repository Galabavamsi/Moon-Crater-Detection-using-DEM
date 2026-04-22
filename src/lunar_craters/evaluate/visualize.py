"""Fig. 12-style overlay: TP / FP / FN circles on the hillshade.

Colour convention (matches Zhou et al. 2018 fig. 12 as closely as we can
without their exact RGB values):

* **TP** (matched detection AND reference) -> **green**
* **FP** (detection with no matching reference) -> **red**
* **FN** (reference with no matching detection) -> **yellow**

A second pass draws the **reference** crater for each TP as a thin
**white** dashed circle so the reader can compare predicted vs. true
size.  This is exactly the "common craters" colour-coding used in the
paper.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib.colors import LightSource
from matplotlib.patches import Circle

from .matcher import MatchResult


# Approximate "1 deg lat = N km" on the Moon (varies < 0.5% with lat).
DEG_PER_KM_LAT = 1.0 / 30.3


def _hillshade(z: np.ndarray) -> np.ndarray:
    z_f = np.ma.filled(np.ma.masked_invalid(z), float(np.nanmean(z)))
    return LightSource(azdeg=315, altdeg=45).hillshade(z_f, vert_exag=1.0)


def _crop(arr, bounds, bbox):
    if bbox is None:
        return arr, bounds
    lon_min, lon_max, lat_min, lat_max = bbox
    h, w = arr.shape
    px_w = (bounds.right - bounds.left) / w
    px_h = (bounds.top - bounds.bottom) / h
    col0 = int(max(0, np.floor((lon_min - bounds.left) / px_w)))
    col1 = int(min(w, np.ceil((lon_max - bounds.left) / px_w)))
    row0 = int(max(0, np.floor((bounds.top - lat_max) / px_h)))
    row1 = int(min(h, np.ceil((bounds.top - lat_min) / px_h)))
    new_bounds = type(bounds)(
        left=bounds.left + col0 * px_w,
        bottom=bounds.top - row1 * px_h,
        right=bounds.left + col1 * px_w,
        top=bounds.top - row0 * px_h,
    )
    return arr[row0:row1, col0:col1], new_bounds


def render_fig12(
    dem_path: Path,
    *,
    detected_lon: np.ndarray, detected_lat: np.ndarray, detected_diam: np.ndarray,
    reference_lon: np.ndarray, reference_lat: np.ndarray, reference_diam: np.ndarray,
    match_result: MatchResult,
    out_path: Path,
    bbox: tuple[float, float, float, float] | None = None,
    title: str | None = None,
    dpi: int = 180,
    deg_per_km_lat: float = DEG_PER_KM_LAT,
    show_reference_outline_for_tp: bool = True,
    min_diameter_km: float = 0.0,
) -> None:
    """Render the TP / FP / FN overlay panel and save it to ``out_path``."""
    with rasterio.open(dem_path) as ds:
        z = ds.read(1, masked=True).astype(np.float32)
        bounds = ds.bounds

    z, bounds = _crop(z, bounds, bbox)
    shaded = _hillshade(z)

    aspect = (bounds.top - bounds.bottom) / (bounds.right - bounds.left)
    fig_w = 12
    fig_h = max(4, fig_w * aspect)
    fig, ax = plt.subplots(figsize=(fig_w, fig_h))
    extent = (bounds.left, bounds.right, bounds.bottom, bounds.top)
    ax.imshow(shaded, cmap="gray", extent=extent, interpolation="nearest")

    tp_det = {i for i, _ in match_result.tp_pairs}
    tp_ref = {j for _, j in match_result.tp_pairs}

    def _in_view(lon: float, lat: float) -> bool:
        if bbox is None:
            return True
        lon_min, lon_max, lat_min, lat_max = bbox
        return (lon_min <= lon <= lon_max) and (lat_min <= lat <= lat_max)

    n_tp = n_fp = n_fn = 0

    # ---- TP detections (green) ----------------------------------------------
    for i in sorted(tp_det):
        d = float(detected_diam[i])
        if d < min_diameter_km:
            continue
        lon, lat = float(detected_lon[i]), float(detected_lat[i])
        if not _in_view(lon, lat):
            continue
        ax.add_patch(Circle(
            (lon, lat), radius=(d / 2.0) * deg_per_km_lat,
            fill=False, edgecolor=(0.10, 0.85, 0.20), linewidth=1.4,
            label="_TP_" if n_tp else "TP (matched)",
        ))
        n_tp += 1

    # ---- TP reference outlines (white dashed) -------------------------------
    if show_reference_outline_for_tp:
        for j in sorted(tp_ref):
            d = float(reference_diam[j])
            if d < min_diameter_km:
                continue
            lon, lat = float(reference_lon[j]), float(reference_lat[j])
            if not _in_view(lon, lat):
                continue
            ax.add_patch(Circle(
                (lon, lat), radius=(d / 2.0) * deg_per_km_lat,
                fill=False, edgecolor="white", linewidth=0.6, linestyle="--",
            ))

    # ---- FP detections (red) ------------------------------------------------
    for i in match_result.fp_indices:
        d = float(detected_diam[i])
        if d < min_diameter_km:
            continue
        lon, lat = float(detected_lon[i]), float(detected_lat[i])
        if not _in_view(lon, lat):
            continue
        ax.add_patch(Circle(
            (lon, lat), radius=(d / 2.0) * deg_per_km_lat,
            fill=False, edgecolor=(0.95, 0.20, 0.20), linewidth=1.0,
            label="_FP_" if n_fp else "FP (no match)",
        ))
        n_fp += 1

    # ---- FN references (yellow) --------------------------------------------
    for j in match_result.fn_indices:
        d = float(reference_diam[j])
        if d < min_diameter_km:
            continue
        lon, lat = float(reference_lon[j]), float(reference_lat[j])
        if not _in_view(lon, lat):
            continue
        ax.add_patch(Circle(
            (lon, lat), radius=(d / 2.0) * deg_per_km_lat,
            fill=False, edgecolor=(1.0, 0.85, 0.10), linewidth=1.0,
            label="_FN_" if n_fn else "FN (missed)",
        ))
        n_fn += 1

    ax.set_xlabel("Longitude (deg E)")
    ax.set_ylabel("Latitude (deg N)")
    ax.set_xlim(bounds.left, bounds.right)
    ax.set_ylim(bounds.bottom, bounds.top)

    # Custom legend (Circle is a Patch; legend can pick up labels we set above).
    handles = [
        plt.Line2D([0], [0], marker="o", linestyle="", markerfacecolor="none",
                   markeredgecolor=(0.10, 0.85, 0.20), markersize=10,
                   label=f"TP (matched, n={n_tp})"),
        plt.Line2D([0], [0], marker="o", linestyle="", markerfacecolor="none",
                   markeredgecolor=(0.95, 0.20, 0.20), markersize=10,
                   label=f"FP (no match, n={n_fp})"),
        plt.Line2D([0], [0], marker="o", linestyle="", markerfacecolor="none",
                   markeredgecolor=(1.0, 0.85, 0.10), markersize=10,
                   label=f"FN (missed, n={n_fn})"),
    ]
    if show_reference_outline_for_tp:
        handles.append(plt.Line2D(
            [0], [0], marker="o", linestyle="--", markerfacecolor="none",
            markeredgecolor="white", markersize=10, color="white",
            label="reference outline of TP",
        ))
    ax.legend(handles=handles, loc="lower right", fontsize=8, framealpha=0.85)

    if title:
        ax.set_title(title, fontsize=11)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out_path, dpi=dpi, bbox_inches="tight")
    plt.close(fig)
