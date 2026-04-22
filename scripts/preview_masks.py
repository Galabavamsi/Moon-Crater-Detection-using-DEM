"""QA preview: overlay SOA / PT / SP masks on the hillshade.

Produces a 2x2 panel PNG showing:

    [hillshade]                [hillshade + SOA mask]
    [hillshade + PT mask]      [hillshade + SP mask]

This is the visual gate before threshold tuning -- if the SP overlay
already traces visible crater rims, the pipeline is qualitatively sane and
we move to morphology.  If not, we adjust thresholds in ``configs/*.yaml``
before adding more processing.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import rasterio
import typer
from matplotlib.colors import LightSource

from lunar_craters.utils.logging import get_logger

app = typer.Typer(
    help="Render a 2x2 hillshade + masks overlay for QA.",
    add_completion=False,
)
log = get_logger(__name__)


def _load(path: Path) -> tuple[np.ndarray, rasterio.coords.BoundingBox]:
    with rasterio.open(path) as ds:
        return ds.read(1, masked=True).astype(np.float32), ds.bounds


def _hillshade(z: np.ndarray, azimuth: float = 315.0, altitude: float = 45.0) -> np.ndarray:
    z_f = np.ma.filled(np.ma.masked_invalid(z), float(np.nanmean(z)))
    return LightSource(azdeg=azimuth, altdeg=altitude).hillshade(z_f, vert_exag=1.0)


def _overlay(
    ax,
    base: np.ndarray,
    bounds,
    mask: np.ndarray | None,
    color: tuple[float, float, float, float],
    title: str,
) -> None:
    extent = (bounds.left, bounds.right, bounds.bottom, bounds.top)
    ax.imshow(base, cmap="gray", extent=extent, interpolation="nearest")
    if mask is not None:
        rgba = np.zeros((*mask.shape, 4), dtype=np.float32)
        rgba[mask > 0] = color
        ax.imshow(rgba, extent=extent, interpolation="nearest")
    ax.set_title(title, fontsize=11)
    ax.set_xlabel("Longitude (deg E)", fontsize=9)
    ax.set_ylabel("Latitude (deg N)", fontsize=9)
    ax.tick_params(labelsize=8)


def _crop_to_bbox(
    arr: np.ndarray,
    bounds,
    bbox: tuple[float, float, float, float] | None,
):
    """Crop a (rows, cols) array to ``bbox = (lon_min, lon_max, lat_min, lat_max)``."""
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


@app.command()
def main(
    dem: Path = typer.Option(Path("data/interim/dem_roi.tif"), exists=True),
    soa_mask: Path = typer.Option(Path("data/interim/soa_mask.tif"), exists=True),
    pt_mask: Path = typer.Option(Path("data/interim/pt_mask.tif"), exists=True),
    sp_mask: Path = typer.Option(Path("data/interim/sp_mask.tif"), exists=True),
    out: Path = typer.Option(Path("results/figures/preprocess_overlays.png")),
    dpi: int = typer.Option(180),
    zoom_lon_min: float | None = typer.Option(None, help="Optional zoom bbox (deg E)."),
    zoom_lon_max: float | None = typer.Option(None),
    zoom_lat_min: float | None = typer.Option(None),
    zoom_lat_max: float | None = typer.Option(None),
) -> None:
    """Render the QA overlay panel (optionally cropped to a zoom bbox)."""
    dem_arr, bounds = _load(dem)
    soa_m, _ = _load(soa_mask)
    pt_m, _ = _load(pt_mask)
    sp_m, _ = _load(sp_mask)

    if all(v is not None for v in (zoom_lon_min, zoom_lon_max, zoom_lat_min, zoom_lat_max)):
        bbox = (zoom_lon_min, zoom_lon_max, zoom_lat_min, zoom_lat_max)
        dem_arr, bounds = _crop_to_bbox(dem_arr, bounds, bbox)
        soa_m, _ = _crop_to_bbox(soa_m, _load(soa_mask)[1], bbox)
        pt_m, _ = _crop_to_bbox(pt_m, _load(pt_mask)[1], bbox)
        sp_m, _ = _crop_to_bbox(sp_m, _load(sp_mask)[1], bbox)

    shaded = _hillshade(dem_arr)

    aspect_ratio = (bounds.top - bounds.bottom) / (bounds.right - bounds.left)
    fig_w = 12
    fig_h = max(6, fig_w * aspect_ratio)
    fig, axes = plt.subplots(2, 2, figsize=(fig_w, fig_h), constrained_layout=True)

    _overlay(axes[0, 0], shaded, bounds, None, (1, 1, 1, 1), "Hillshade only")
    _overlay(axes[0, 1], shaded, bounds, soa_m, (1.0, 0.20, 0.20, 0.55),
             "+ SOA mask (red)")
    _overlay(axes[1, 0], shaded, bounds, pt_m, (0.10, 0.55, 1.0, 0.55),
             "+ Positive-terrain mask (blue)")
    _overlay(axes[1, 1], shaded, bounds, sp_m, (0.10, 1.0, 0.20, 0.85),
             "+ SP mask = SOA AND PT (green)")

    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    log.info("[ok] wrote %s", out)


if __name__ == "__main__":
    app()
