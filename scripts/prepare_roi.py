"""Crop a SLDEM2015 tile to a configured ROI and write a GeoTIFF.

Usage
-----

    python scripts/prepare_roi.py run --config configs/mare.yaml

The config is a YAML file (see ``configs/default.yaml`` for the schema) that
specifies:

*   ``io.dem_path``   — directory containing the ``.IMG``/``.LBL`` pair.
*   ``io.ppd``        — preferred resolution (used to disambiguate when
                        multiple tiles are present in the directory).
*   ``roi.bbox_deg``  — ``[lon_min, lon_max, lat_min, lat_max]``.

Output is a single-band, float32 GeoTIFF at ``--out`` (default
``data/interim/dem_roi.tif``) in **metres**, with a deflate-compressed,
tiled layout suitable for downstream random access.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import numpy as np
import rasterio
import typer
import yaml
from rasterio.transform import from_origin

from lunar_craters.io import read_pds
from lunar_craters.utils.logging import get_logger, stage_timer

app = typer.Typer(
    help="Crop a SLDEM2015 tile to a configured ROI and write a GeoTIFF.",
    add_completion=False,
)
log = get_logger(__name__)


def _load_config(path: Path) -> dict[str, Any]:
    """Load a YAML config, resolving a single-level ``extends:`` reference."""
    with path.open() as f:
        cfg: dict[str, Any] = yaml.safe_load(f)
    if "extends" in cfg:
        base_path = (path.parent / cfg["extends"]).resolve()
        base = _load_config(base_path)
        merged = _deep_merge(base, cfg)
        merged.pop("extends", None)
        return merged
    return cfg


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _pick_tile(dem_dir: Path, ppd: int) -> Path:
    """Pick the first ``.IMG`` in ``dem_dir`` whose name encodes the given ppd."""
    candidates = sorted(dem_dir.glob("*.IMG")) + sorted(dem_dir.glob("*.img"))
    if not candidates:
        raise FileNotFoundError(f"No .IMG files found in {dem_dir}")
    preferred = [p for p in candidates if f"_{ppd}_" in p.name]
    return preferred[0] if preferred else candidates[0]


@app.command()
def run(
    config: Path = typer.Option(..., exists=True, help="YAML config file"),
    dem_file: Optional[Path] = typer.Option(
        None,
        help="Explicit path to a SLDEM2015 .IMG. Defaults to auto-pick from io.dem_path.",
    ),
    out: Path = typer.Option(
        Path("data/interim/dem_roi.tif"),
        help="Output GeoTIFF path (single band, float32, meters).",
    ),
) -> None:
    """Crop the configured SLDEM2015 tile to the ROI bounding box."""
    cfg = _load_config(config)
    roi = cfg["roi"]
    lon_min, lon_max, lat_min, lat_max = roi["bbox_deg"]
    log.info(
        "ROI '%s'  lon=[%g, %g]  lat=[%g, %g]",
        roi["name"], lon_min, lon_max, lat_min, lat_max,
    )

    if dem_file is None:
        dem_file = _pick_tile(Path(cfg["io"]["dem_path"]), int(cfg["io"]["ppd"]))
    log.info("DEM tile: %s", dem_file)

    with stage_timer(log, "parse label + open memmap"):
        img = read_pds(dem_file, memmap=True, convert_to_meters=False)
    gt = img.geotransform
    log.info(
        "tile %d x %d  res=%g ppd  body_r=%g km  unit=%s",
        gt.n_lines, gt.n_samples, gt.map_resolution, gt.body_radius_km, img.unit,
    )

    with stage_timer(log, "compute ROI window"):
        row_slice, col_slice = gt.window_for_bbox(lon_min, lon_max, lat_min, lat_max)
    rows = row_slice.stop - row_slice.start
    cols = col_slice.stop - col_slice.start
    log.info(
        "window rows[%d:%d] cols[%d:%d]  size=%d x %d px",
        row_slice.start, row_slice.stop, col_slice.start, col_slice.stop, rows, cols,
    )

    with stage_timer(log, "crop + convert to meters"):
        crop = np.ascontiguousarray(img.array[row_slice, col_slice]).astype(np.float32)
        if img.unit.lower() in {"kilometer", "kilometre", "km"}:
            crop *= np.float32(1000.0)
            unit_out = "meter"
        else:
            unit_out = img.unit

    with stage_timer(log, f"write {out}"):
        out.parent.mkdir(parents=True, exist_ok=True)
        lon_ul = gt.lon_of_col(col_slice.start)
        lat_ul = gt.lat_of_row(row_slice.start)
        pix_deg = 1.0 / gt.map_resolution
        transform = from_origin(float(lon_ul), float(lat_ul), pix_deg, pix_deg)
        # A sphere-of-radius-R lunar GEOGCRS.  rasterio/gdal accept this form
        # and QGIS renders it correctly with an on-the-fly lunar CRS.
        r_m = gt.body_radius_km * 1000.0
        crs = f"+proj=longlat +a={r_m} +b={r_m} +no_defs"

        profile = {
            "driver": "GTiff",
            "height": rows,
            "width": cols,
            "count": 1,
            "dtype": "float32",
            "crs": crs,
            "transform": transform,
            "compress": "deflate",
            "predictor": 3,           # floating-point predictor
            "tiled": True,
            "blockxsize": 512,
            "blockysize": 512,
            "nodata": float("nan"),
        }
        with rasterio.open(out, "w", **profile) as ds:
            ds.write(crop, 1)
            ds.update_tags(
                UNIT=unit_out,
                ROI=str(roi["name"]),
                SOURCE=dem_file.name,
                PPD=str(int(gt.map_resolution)),
                LON_MIN=f"{lon_min:.6f}",
                LON_MAX=f"{lon_max:.6f}",
                LAT_MIN=f"{lat_min:.6f}",
                LAT_MAX=f"{lat_max:.6f}",
            )

    log.info(
        "[ok] wrote %s  shape=%d x %d  mean=%.2f m  std=%.2f m  min=%.2f  max=%.2f",
        out, rows, cols, float(crop.mean()), float(crop.std()),
        float(crop.min()), float(crop.max()),
    )


if __name__ == "__main__":
    app()
