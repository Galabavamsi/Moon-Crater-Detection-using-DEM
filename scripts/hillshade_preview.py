"""Render a hillshade PNG from a cropped DEM GeoTIFF.

Purely a QA step — proves the ROI crop is geographically correct and that
downstream stages will receive sensible elevation values.  Not part of the
scientific pipeline.

Example
-------

    python scripts/hillshade_preview.py \\
        --dem data/interim/dem_roi.tif \\
        --out results/figures/dem_roi_hillshade.png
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
    help="Render a hillshade PNG from a DEM GeoTIFF.",
    add_completion=False,
)
log = get_logger(__name__)


@app.command()
def render(
    dem: Path = typer.Option(
        Path("data/interim/dem_roi.tif"),
        exists=True,
        help="Input single-band DEM GeoTIFF (meters).",
    ),
    out: Path = typer.Option(
        Path("results/figures/dem_roi_hillshade.png"),
        help="Output PNG path.",
    ),
    azimuth: float = typer.Option(315.0, help="Sun azimuth (degrees, 0 = N, clockwise)."),
    altitude: float = typer.Option(45.0, help="Sun elevation above horizon (degrees)."),
    vert_exag: float = typer.Option(1.0, help="Vertical exaggeration factor."),
    dpi: int = typer.Option(200, help="PNG resolution."),
) -> None:
    """Render a shaded-relief preview of a DEM crop."""
    with rasterio.open(dem) as ds:
        z = ds.read(1, masked=True).astype(np.float32)
        bounds = ds.bounds
        tags = ds.tags()
    # Fill masked pixels with the scene mean so hillshade doesn't crash on NaNs.
    z_filled = np.ma.filled(z, np.nanmean(z))
    ls = LightSource(azdeg=azimuth, altdeg=altitude)
    shaded = ls.hillshade(z_filled, vert_exag=vert_exag)

    out.parent.mkdir(parents=True, exist_ok=True)
    aspect_ratio = (bounds.top - bounds.bottom) / (bounds.right - bounds.left)
    fig_w = 10
    fig_h = max(2, fig_w * aspect_ratio)
    fig, ax = plt.subplots(figsize=(fig_w, fig_h))
    ax.imshow(
        shaded,
        cmap="gray",
        extent=(bounds.left, bounds.right, bounds.bottom, bounds.top),
    )
    ax.set_xlabel("Longitude (deg E)")
    ax.set_ylabel("Latitude (deg N)")
    roi = tags.get("ROI", dem.stem)
    ax.set_title(
        f"Hillshade  ROI={roi}  sun az={azimuth:g}° alt={altitude:g}°"
    )
    fig.tight_layout()
    fig.savefig(out, dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    log.info("[ok] wrote %s", out)


if __name__ == "__main__":
    app()
