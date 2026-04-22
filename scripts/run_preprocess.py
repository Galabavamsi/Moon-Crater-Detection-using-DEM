"""Run the Phase-2 preprocessing pipeline on a cropped DEM GeoTIFF.

Inputs
------

    --dem       data/interim/dem_roi.tif       (output of prepare_roi.py)
    --config    configs/mare.yaml              (for thresholds + region tag)

Outputs (in ``data/interim/``)
------------------------------

    aspect.tif        aspect angle [0, 360), -1 = flat / border
    soa_obv.tif       SOA on the obverse DEM
    soa_rev.tif       SOA on the reverse DEM
    soa.tif           min(soa_obv, soa_rev)  -- the "corrected" SOA
    dem_smooth.tif    3x3 mean-smoothed DEM
    pt.tif            DEM - smoothed   (signed, in metres)
    soa_mask.tif      uint8 binary mask, soa >= tau_soa
    pt_mask.tif       uint8 binary mask, pt  >= tau_pt
    sp_mask.tif       uint8 binary mask, soa_mask AND pt_mask  -- the SP raster

All output rasters share the geotransform and CRS of the input DEM.

Example
-------

    python scripts/run_preprocess.py \\
        --dem data/interim/dem_roi.tif \\
        --config configs/mare.yaml
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import rasterio
import typer
import yaml

from lunar_craters.gpu import get_backend, is_cuda_available
from lunar_craters.gpu.accel import run_preprocess_on_device
from lunar_craters.preprocess import grid_spacing_for_roi
from lunar_craters.utils.logging import get_logger, stage_timer

app = typer.Typer(
    help="Run Phase-2 preprocessing (aspect/SOA/PT/fusion) on a DEM crop.",
    add_completion=False,
)
log = get_logger(__name__)


def _load_config(path: Path) -> dict[str, Any]:
    with path.open() as f:
        cfg: dict[str, Any] = yaml.safe_load(f)
    if "extends" in cfg:
        base = _load_config((path.parent / cfg["extends"]).resolve())
        cfg = _deep_merge(base, cfg)
        cfg.pop("extends", None)
    return cfg


def _deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _write_like(
    src: rasterio.io.DatasetReader,
    out_path: Path,
    arr: np.ndarray,
    *,
    dtype: str,
    nodata: float | int | None,
    tags: dict[str, str] | None = None,
) -> None:
    profile = {
        "driver": "GTiff",
        "height": arr.shape[0],
        "width": arr.shape[1],
        "count": 1,
        "dtype": dtype,
        "crs": src.crs,
        "transform": src.transform,
        "compress": "deflate",
        "predictor": 3 if dtype.startswith("float") else 2,
        "tiled": True,
        "blockxsize": 512,
        "blockysize": 512,
        "nodata": nodata,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(out_path, "w", **profile) as ds:
        ds.write(arr.astype(dtype, copy=False), 1)
        if tags:
            ds.update_tags(**tags)


@app.command()
def main(
    dem: Path = typer.Option(
        Path("data/interim/dem_roi.tif"),
        exists=True,
        help="Input DEM GeoTIFF (output of prepare_roi.py).",
    ),
    config: Path = typer.Option(..., exists=True, help="YAML config file."),
    out_dir: Path = typer.Option(
        Path("data/interim"),
        help="Output directory for all interim rasters.",
    ),
    device: str = typer.Option(
        "config",
        help=(
            "Compute backend: 'cpu' | 'cuda' | 'auto' | 'config'. "
            "'config' (default) reads `compute.device` from the YAML; "
            "'auto' uses cuda when cupy is importable, else cpu."
        ),
    ),
) -> None:
    """Run aspect + SOA pair + smoothing + positive terrain + fusion."""
    cfg = _load_config(config)
    tau_soa = float(cfg["thresholds"]["tau_soa"])
    tau_pt = float(cfg["thresholds"]["tau_pt"])
    smooth_window = int(cfg["preprocess"]["smoothing_window"])
    aspect_smooth_window = int(
        cfg["preprocess"].get("aspect_input_smoothing_window", 1)
    )
    region = str(cfg["roi"]["name"])

    if device == "config":
        device = str(cfg.get("compute", {}).get("device", "cpu")).lower()
    backend = get_backend(device)
    log.info(
        "compute backend: %s (cuda %s)",
        backend.name,
        "available" if is_cuda_available() else "unavailable",
    )

    log.info(
        "config: region=%s  tau_soa=%g  tau_pt=%g m  smooth_window=%d  "
        "aspect_input_smooth_window=%d",
        region, tau_soa, tau_pt, smooth_window, aspect_smooth_window,
    )

    with rasterio.open(dem) as src:
        dem_arr = src.read(1, masked=True).astype(np.float32)
        dem_arr = np.ma.filled(dem_arr, np.nan)
        height = src.height
        width = src.width
        # Pull body radius / ppd from the source GeoTIFF tags written by prepare_roi.py
        tags = src.tags()
        ppd = float(tags.get("PPD", 256))
        # ROI center latitude for grid-spacing approximation
        # (We use the file's own extent to be self-consistent.)
        bounds = src.bounds
        center_lat = float((bounds.top + bounds.bottom) / 2.0)
        # Body radius is encoded in the CRS PROJ string, but easiest to read
        # from the config-implied default (Moon = 1737.4 km).
        body_r_km = 1737.4
        gx, gy = grid_spacing_for_roi(body_r_km, ppd, center_lat)
        log.info(
            "raster %dx%d  ppd=%g  center_lat=%.3f  gx=%.2f m  gy=%.2f m",
            height, width, ppd, center_lat, gx, gy,
        )

        # ---- aspect + SOA + smoothing + PT + threshold + fusion (one device call)
        with stage_timer(
            log,
            (
                f"preprocess pipeline on {backend.name} "
                f"(aspect_smooth={aspect_smooth_window}, smooth={smooth_window})"
            ),
        ):
            outputs = run_preprocess_on_device(
                dem_arr,
                gx=gx,
                gy=gy,
                tau_soa=tau_soa,
                tau_pt=tau_pt,
                smooth_window=smooth_window,
                aspect_smooth_window=aspect_smooth_window,
                backend=backend,
            )

        aspect = outputs.aspect
        soa_obv = outputs.soa_obv
        soa_rev = outputs.soa_rev
        soa_corr = outputs.soa_corr
        dem_smoothed = outputs.dem_smoothed
        pt_diff = outputs.pt_diff
        soa_mask = outputs.soa_mask
        pt_mask_u8 = outputs.pt_mask
        sp_mask = outputs.sp_mask

        # ---- write all rasters ---------------------------------------------------
        out_dir.mkdir(parents=True, exist_ok=True)
        common_tags = {
            "REGION": region,
            "TAU_SOA": f"{tau_soa:g}",
            "TAU_PT": f"{tau_pt:g}",
            "ASPECT_INPUT_SMOOTH_WINDOW": str(aspect_smooth_window),
            "PT_SMOOTH_WINDOW": str(smooth_window),
            "BACKEND": backend.name,
        }

        with stage_timer(log, "write rasters"):
            _write_like(src, out_dir / "aspect.tif",   aspect,       dtype="float32", nodata=-1.0, tags=common_tags)
            _write_like(src, out_dir / "soa_obv.tif",  soa_obv,      dtype="float32", nodata=0.0,  tags=common_tags)
            _write_like(src, out_dir / "soa_rev.tif",  soa_rev,      dtype="float32", nodata=0.0,  tags=common_tags)
            _write_like(src, out_dir / "soa.tif",      soa_corr,     dtype="float32", nodata=0.0,  tags=common_tags)
            _write_like(src, out_dir / "dem_smooth.tif", dem_smoothed, dtype="float32", nodata=float("nan"), tags=common_tags)
            _write_like(src, out_dir / "pt.tif",       pt_diff,      dtype="float32", nodata=float("nan"), tags=common_tags)
            _write_like(src, out_dir / "soa_mask.tif", soa_mask,     dtype="uint8",   nodata=0,    tags=common_tags)
            _write_like(src, out_dir / "pt_mask.tif",  pt_mask_u8,   dtype="uint8",   nodata=0,    tags=common_tags)
            _write_like(src, out_dir / "sp_mask.tif",  sp_mask,      dtype="uint8",   nodata=0,    tags=common_tags)

    # Diagnostics: show how much area each mask covers and SOA distribution
    n_total = sp_mask.size
    log.info(
        "soa_corr stats:  min=%.3f  median=%.3f  p90=%.3f  p99=%.3f  max=%.3f",
        float(np.nanmin(soa_corr)), float(np.nanmedian(soa_corr)),
        float(np.nanpercentile(soa_corr, 90)),
        float(np.nanpercentile(soa_corr, 99)),
        float(np.nanmax(soa_corr)),
    )
    log.info(
        "pt diff stats:   min=%.3f  median=%.3f  p90=%.3f  p99=%.3f  max=%.3f  (metres)",
        float(np.nanmin(pt_diff)), float(np.nanmedian(pt_diff)),
        float(np.nanpercentile(pt_diff, 90)),
        float(np.nanpercentile(pt_diff, 99)),
        float(np.nanmax(pt_diff)),
    )
    log.info(
        "mask coverage:  SOA=%5.2f%%  PT=%5.2f%%  SP=%5.2f%%",
        100.0 * soa_mask.sum() / n_total,
        100.0 * pt_mask_u8.sum() / n_total,
        100.0 * sp_mask.sum() / n_total,
    )
    log.info("[ok] wrote 9 rasters into %s", out_dir)


if __name__ == "__main__":
    app()
