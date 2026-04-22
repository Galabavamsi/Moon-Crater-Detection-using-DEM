"""Render detected craters as circles overlaid on the hillshade."""
from __future__ import annotations

import csv
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import rasterio
import typer
from matplotlib.colors import LightSource
from matplotlib.patches import Circle

from lunar_craters.utils.logging import get_logger

app = typer.Typer(add_completion=False)
log = get_logger(__name__)


def _hillshade(z: np.ndarray, az: float = 315.0, alt: float = 45.0) -> np.ndarray:
    z_f = np.ma.filled(np.ma.masked_invalid(z), float(np.nanmean(z)))
    return LightSource(azdeg=az, altdeg=alt).hillshade(z_f, vert_exag=1.0)


def _crop_to_bbox(arr: np.ndarray, bounds, bbox):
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
    craters_csv: Path = typer.Option(Path("data/processed/craters.csv"), exists=True),
    out: Path = typer.Option(Path("results/figures/craters_overlay.png")),
    dpi: int = typer.Option(180),
    zoom_lon_min: float | None = typer.Option(None),
    zoom_lon_max: float | None = typer.Option(None),
    zoom_lat_min: float | None = typer.Option(None),
    zoom_lat_max: float | None = typer.Option(None),
    min_diameter_km: float = typer.Option(0.0, help="Hide craters smaller than this."),
    color_by: str = typer.Option(
        "diameter", help="diameter | completeness | residual",
    ),
) -> None:
    """Render circles from craters.csv on the hillshade."""
    with rasterio.open(dem) as ds:
        z = ds.read(1, masked=True).astype(np.float32)
        bounds = ds.bounds

    bbox = None
    if all(v is not None for v in (zoom_lon_min, zoom_lon_max, zoom_lat_min, zoom_lat_max)):
        bbox = (zoom_lon_min, zoom_lon_max, zoom_lat_min, zoom_lat_max)
        z, bounds = _crop_to_bbox(z, bounds, bbox)

    shaded = _hillshade(z)

    rows = []
    with craters_csv.open() as f:
        reader = csv.DictReader(f)
        for r in reader:
            rows.append({k: v for k, v in r.items()})

    log.info("loaded %d craters", len(rows))
    if bbox is not None:
        rows = [
            r for r in rows
            if zoom_lon_min <= float(r["center_lon"]) <= zoom_lon_max
            and zoom_lat_min <= float(r["center_lat"]) <= zoom_lat_max
        ]
    rows = [r for r in rows if float(r["diameter_km"]) >= min_diameter_km]
    log.info("plotting %d craters in the chosen frame", len(rows))

    aspect = (bounds.top - bounds.bottom) / (bounds.right - bounds.left)
    fig_w = 12
    fig_h = max(4, fig_w * aspect)
    fig, ax = plt.subplots(figsize=(fig_w, fig_h))
    ax.imshow(
        shaded, cmap="gray",
        extent=(bounds.left, bounds.right, bounds.bottom, bounds.top),
    )
    ax.set_xlabel("Longitude (deg E)")
    ax.set_ylabel("Latitude (deg N)")

    # ---- colour-by selector --------------------------------------------------
    if rows:
        if color_by == "diameter":
            vals = np.array([float(r["diameter_km"]) for r in rows])
            cmap = plt.get_cmap("viridis")
            norm = plt.Normalize(vmin=vals.min(), vmax=vals.max())
            label = "diameter (km)"
        elif color_by == "completeness":
            vals = np.array([float(r["completeness"]) for r in rows])
            cmap = plt.get_cmap("plasma")
            norm = plt.Normalize(vmin=0.0, vmax=1.0)
            label = "arc completeness"
        elif color_by == "residual":
            vals = np.array([float(r["residual_px"]) for r in rows])
            cmap = plt.get_cmap("magma_r")
            norm = plt.Normalize(vmin=0.0, vmax=max(1e-6, float(vals.max())))
            label = "fit residual (px)"
        else:
            raise typer.BadParameter(f"unknown color_by={color_by}")
    else:
        vals = np.array([])
        cmap = plt.get_cmap("viridis")
        norm = plt.Normalize(0, 1)
        label = ""

    deg_per_km_lat = 1.0 / 30.3   # ~1 deg lat = 30.3 km on the Moon
    for r, v in zip(rows, vals, strict=True):
        d_km = float(r["diameter_km"])
        radius_deg = (d_km / 2.0) * deg_per_km_lat   # circles drawn isotropic in deg
        ax.add_patch(Circle(
            (float(r["center_lon"]), float(r["center_lat"])),
            radius=radius_deg,
            fill=False,
            edgecolor=cmap(norm(v)),
            linewidth=1.2,
        ))

    if rows:
        sm = plt.cm.ScalarMappable(norm=norm, cmap=cmap)
        sm.set_array([])
        cbar = fig.colorbar(sm, ax=ax, fraction=0.04, pad=0.02)
        cbar.set_label(label)

    title = f"Detected craters (n={len(rows)})"
    if bbox is not None:
        title += f"  zoom={bbox}"
    ax.set_title(title, fontsize=11)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    log.info("[ok] wrote %s", out)


if __name__ == "__main__":
    app()
