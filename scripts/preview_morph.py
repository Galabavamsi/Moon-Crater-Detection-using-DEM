"""QA panel showing each morphology stage overlaid on the hillshade."""
from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import rasterio
import typer
from matplotlib.colors import LightSource

from lunar_craters.utils.logging import get_logger

app = typer.Typer(add_completion=False)
log = get_logger(__name__)


def _load(path: Path):
    with rasterio.open(path) as ds:
        return ds.read(1, masked=True).astype(np.float32), ds.bounds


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


@app.command()
def main(
    dem: Path = typer.Option(Path("data/interim/dem_roi.tif")),
    interim: Path = typer.Option(Path("data/interim")),
    out: Path = typer.Option(Path("results/figures/morph_stages.png")),
    dpi: int = typer.Option(180),
    zoom_lon_min: float | None = typer.Option(None),
    zoom_lon_max: float | None = typer.Option(None),
    zoom_lat_min: float | None = typer.Option(None),
    zoom_lat_max: float | None = typer.Option(None),
) -> None:
    """Render hillshade + the 5 morphology stages as a 2x3 panel."""
    bbox = None
    if all(v is not None for v in (zoom_lon_min, zoom_lon_max, zoom_lat_min, zoom_lat_max)):
        bbox = (zoom_lon_min, zoom_lon_max, zoom_lat_min, zoom_lat_max)

    z, bounds = _load(dem)
    z, bounds = _crop(z, bounds, bbox)
    z_f = np.ma.filled(np.ma.masked_invalid(z), float(np.nanmean(z)))
    shaded = LightSource(azdeg=315, altdeg=45).hillshade(z_f, vert_exag=1.0)

    sp_mask, _ = _load(interim / "sp_mask.tif")
    sp_mask, _ = _crop(sp_mask, _load(interim / "sp_mask.tif")[1], bbox)
    stage_arrays = [("SP candidate (input)", sp_mask)]
    for name in ("closed", "thinned", "bridged", "spurred", "opened"):
        path = interim / f"morph_{name}.tif"
        if not path.exists():
            continue
        arr, _ = _load(path)
        arr, _ = _crop(arr, _load(path)[1], bbox)
        stage_arrays.append((name, arr))

    n = len(stage_arrays)
    cols = 3
    rows = (n + cols - 1) // cols
    aspect = (bounds.top - bounds.bottom) / (bounds.right - bounds.left)
    fig_w = 14
    fig_h = max(4, fig_w * aspect * rows / cols * 0.55 + 2)
    fig, axes = plt.subplots(rows, cols, figsize=(fig_w, fig_h), constrained_layout=True)
    axes = np.atleast_2d(axes).ravel()

    extent = (bounds.left, bounds.right, bounds.bottom, bounds.top)
    for ax, (name, arr) in zip(axes, stage_arrays, strict=False):
        ax.imshow(shaded, cmap="gray", extent=extent, interpolation="nearest")
        rgba = np.zeros((*arr.shape, 4), dtype=np.float32)
        rgba[arr > 0] = (0.10, 1.0, 0.20, 0.85)
        ax.imshow(rgba, extent=extent, interpolation="nearest")
        ax.set_title(f"{name}  ({int((arr > 0).sum())} px)", fontsize=10)
        ax.set_xlabel("Lon (°E)", fontsize=8)
        ax.set_ylabel("Lat (°N)", fontsize=8)
        ax.tick_params(labelsize=7)
    for ax in axes[len(stage_arrays):]:
        ax.set_axis_off()

    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    log.info("[ok] wrote %s", out)


if __name__ == "__main__":
    app()
