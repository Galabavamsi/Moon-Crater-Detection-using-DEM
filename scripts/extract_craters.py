"""Run morphology + circle fitting on the SP candidate mask.

Inputs
------

    --sp-mask   data/interim/sp_mask.tif   (output of run_preprocess.py)
    --dem       data/interim/dem_roi.tif   (only used for the geotransform)
    --config    configs/mare.yaml          (morphology + extraction params)

Outputs
-------

    data/processed/craters.csv      one row per detected crater
    data/processed/craters.geojson  same craters as Polygon (circle) features,
                                    ready to drop into QGIS over the DEM
    data/interim/morph_*.tif        intermediate morphology rasters (uint8)

The CSV and GeoJSON share the same crater_id column so they can be joined.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
import typer
import yaml
from rasterio.transform import xy as rasterio_xy

from lunar_craters.detect import (
    ExtractionConfig,
    SE_PLUS_3X3,
    extract_craters,
    iter_components,
    label_components,
    run_morphology,
)
from lunar_craters.preprocess import grid_spacing_for_roi
from lunar_craters.utils.logging import get_logger, stage_timer

app = typer.Typer(
    help="Morphology + circle fitting on the SP candidate mask.",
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


def _write_uint8(src: rasterio.io.DatasetReader, out_path: Path, arr: np.ndarray) -> None:
    profile = {
        "driver": "GTiff",
        "height": arr.shape[0],
        "width": arr.shape[1],
        "count": 1,
        "dtype": "uint8",
        "crs": src.crs,
        "transform": src.transform,
        "compress": "deflate",
        "predictor": 2,
        "tiled": True,
        "blockxsize": 512,
        "blockysize": 512,
        "nodata": 0,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(out_path, "w", **profile) as ds:
        ds.write(arr.astype(np.uint8, copy=False), 1)


def _circle_polygon(lon: float, lat: float, radius_deg_lat: float, radius_deg_lon: float, n: int = 64) -> list[list[float]]:
    """Return a closed polygon ring approximating a circle in degrees-space."""
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    ring = [
        [lon + radius_deg_lon * np.cos(a), lat + radius_deg_lat * np.sin(a)]
        for a in t
    ]
    ring.append(ring[0])
    return ring


@app.command()
def main(
    sp_mask: Path = typer.Option(Path("data/interim/sp_mask.tif"), exists=True),
    dem: Path = typer.Option(
        Path("data/interim/dem_roi.tif"), exists=True,
        help="DEM only used for its geotransform / CRS.",
    ),
    config: Path = typer.Option(..., exists=True),
    out_csv: Path = typer.Option(Path("data/processed/craters.csv")),
    out_geojson: Path = typer.Option(Path("data/processed/craters.geojson")),
    write_intermediates: bool = typer.Option(
        True, help="Also write data/interim/morph_*.tif rasters for QA."
    ),
    device: str = typer.Option(
        "config",
        help=(
            "Compute backend hint: 'cpu' | 'cuda' | 'auto' | 'config'. "
            "Currently only logged: morphology runs on CPU because the LUT-"
            "based bridge/spur stages have no published GPU equivalent. "
            "Use scripts/run_preprocess.py --device cuda for the heavy "
            "aspect/SOA/smoothing work."
        ),
    ),
) -> None:
    """Run morphology -> components -> circle fit -> craters catalog."""
    cfg = _load_config(config)
    morph_cfg = cfg.get("morphology", {})
    ex_cfg = cfg.get("extraction", {})

    if device == "config":
        device = str(cfg.get("compute", {}).get("device", "cpu")).lower()
    log.info("compute backend hint: %s (morphology runs on CPU)", device)

    closing_se_name = morph_cfg.get("closing_se", "plus_3x3")
    do_thin = morph_cfg.get("do_thin", True)
    do_bridge = bool(morph_cfg.get("bridge", True))
    spur_iters = morph_cfg.get("spur_iters", 20)
    if isinstance(spur_iters, str) and spur_iters.lower() == "null":
        spur_iters = None
    min_area = int(morph_cfg.get("min_area", 20))

    # ROI / projection metadata pulled from the DEM tags (written by prepare_roi.py)
    with rasterio.open(sp_mask) as src_mask, rasterio.open(dem) as src_dem:
        sp = src_mask.read(1).astype(bool)
        tags = src_dem.tags()
        ppd = float(tags.get("PPD", 256))
        bounds = src_dem.bounds
        center_lat = float((bounds.top + bounds.bottom) / 2.0)
        body_r_km = 1737.4
        gx, gy = grid_spacing_for_roi(body_r_km, ppd, center_lat)
        transform = src_dem.transform

        log.info("SP mask: %d px set out of %d (%.3f%%)",
                 int(sp.sum()), sp.size, 100.0 * sp.sum() / sp.size)
        log.info(
            "morphology: closing_se=%s do_thin=%s do_bridge=%s spur_iters=%s min_area=%d",
            closing_se_name, do_thin, do_bridge, spur_iters, min_area,
        )

        with stage_timer(log, "morphology chain"):
            stages = run_morphology(
                sp,
                closing_se=SE_PLUS_3X3,
                do_thin=do_thin,
                do_bridge=do_bridge,
                spur_iters=spur_iters,
                min_area=min_area,
            )

        for name, arr in stages.items():
            log.info("  %-8s : %7d px (%.3f %%)", name, int(arr.sum()),
                     100.0 * arr.sum() / arr.size)

        if write_intermediates:
            with stage_timer(log, "write morph_*.tif"):
                for name, arr in stages.items():
                    _write_uint8(src_dem, dem.parent / f"morph_{name}.tif", arr.astype(np.uint8))

        with stage_timer(log, "connected components"):
            labels, n_comp = label_components(stages["opened"])
        log.info("  components found: %d", n_comp)

        ex = ExtractionConfig(
            min_diameter_km=float(ex_cfg.get("min_diameter_km", 0.3)),
            max_diameter_km=float(ex_cfg.get("max_diameter_km", 50.0)),
            min_arc_pixels=int(ex_cfg.get("min_arc_pixels", 8)),
            min_completeness=float(ex_cfg.get("min_completeness", 0.30)),
            fit_residual_max=float(ex_cfg.get("fit_residual_max", 0.25)),
            fit_method=str(ex_cfg.get("circle_fit", "taubin")),
            ransac_inlier_distance=float(ex_cfg.get("ransac_inlier_distance", 1.5)),
            ransac_iterations=int(ex_cfg.get("ransac_iterations", 200)),
        )
        log.info(
            "extraction: method=%s diam=[%.2f,%.2f] km min_arc=%d min_compl=%.2f resid<=%.2f*r",
            ex.fit_method, ex.min_diameter_km, ex.max_diameter_km,
            ex.min_arc_pixels, ex.min_completeness, ex.fit_residual_max,
        )

        def _pixel_to_lonlat(row: float, col: float) -> tuple[float, float]:
            lon, lat = rasterio_xy(transform, row, col, offset="center")
            return float(lon), float(lat)

        with stage_timer(log, f"circle fitting ({ex.fit_method}) over {n_comp} components"):
            craters = extract_craters(
                iter_components(labels, n_comp, min_pixels=ex.min_arc_pixels),
                config=ex,
                pixel_to_lonlat=_pixel_to_lonlat,
                meters_per_pixel=(gy, gx),
            )

    log.info("[ok] kept %d craters out of %d candidate components", len(craters), n_comp)

    # ----- write CSV -----
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    if craters:
        keys = list(craters[0].as_dict().keys())
        with out_csv.open("w") as f:
            f.write(",".join(keys) + "\n")
            for r in craters:
                d = r.as_dict()
                f.write(",".join(_fmt(d[k]) for k in keys) + "\n")
    else:
        out_csv.write_text("crater_id,label,pixel_cy,pixel_cx,pixel_radius,diameter_px,"
                           "diameter_m,diameter_km,center_lon,center_lat,n_points,"
                           "completeness,residual_px,fit_method\n")
    log.info("[ok] wrote %s", out_csv)

    # ----- write GeoJSON polygon ring per crater -----
    deg_per_m_lat = 1.0 / gy
    deg_per_m_lon_at_center = 1.0 / gx
    features = []
    for r in craters:
        radius_m = r.diameter_m / 2.0
        ring = _circle_polygon(
            r.center_lon, r.center_lat,
            radius_deg_lat=radius_m * deg_per_m_lat,
            radius_deg_lon=radius_m * deg_per_m_lon_at_center,
        )
        features.append({
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [ring]},
            "properties": {
                "crater_id": r.crater_id,
                "diameter_km": r.diameter_km,
                "n_points": r.n_points,
                "completeness": r.completeness,
                "residual_px": r.residual_px,
                "fit_method": r.fit_method,
            },
        })
    out_geojson.parent.mkdir(parents=True, exist_ok=True)
    out_geojson.write_text(json.dumps(
        {"type": "FeatureCollection", "features": features},
        indent=None,
    ))
    log.info("[ok] wrote %s", out_geojson)


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:.6g}"
    return str(v)


if __name__ == "__main__":
    app()
