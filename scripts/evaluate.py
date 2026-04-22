"""Evaluate detected craters against a reference catalog.

Inputs
------

    --detected   data/processed/craters.csv        (output of extract_craters.py)
    --reference  data/external/<catalog>.csv       (LU60645, Robbins, named, ...)
    --dem        data/interim/dem_roi.tif          (only used for the geotransform
                                                    + the Fig. 12 hillshade)
    --config     configs/mare.yaml                 (tolerances + ROI bounds)

Outputs
-------

    results/metrics/metrics.json                   D, B, Q, P, R, F1
    results/metrics/matched_pairs.csv              (det_id, ref_id, distance_km, diam_ratio)
    results/figures/fig12_overlay.png              TP/FP/FN circles on hillshade
    results/figures/fig12_overlay_zoom.png         Optional zoomed-in version
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
import typer
import yaml

from lunar_craters.evaluate import (
    MatchConfig,
    compute_metrics,
    filter_to_roi,
    great_circle_distance_km,
    load_generic_csv,
    load_lu60645,
    load_robbins_2018,
    match_catalogs,
    records_to_arrays,
    render_fig12,
)
from lunar_craters.utils.logging import get_logger, stage_timer

app = typer.Typer(add_completion=False, help="Evaluate craters vs. a reference catalog.")
log = get_logger(__name__)


def _load_config(path: Path) -> dict[str, Any]:
    with path.open() as f:
        cfg: dict[str, Any] = yaml.safe_load(f)
    if "extends" in cfg:
        base = _load_config((path.parent / cfg["extends"]).resolve())
        cfg = _deep_merge(base, cfg)
        cfg.pop("extends", None)
    return cfg


def _deep_merge(base, over):
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _load_reference(path: Path, fmt: str):
    if fmt == "robbins":
        return load_robbins_2018(path)
    if fmt == "lu60645":
        return load_lu60645(path)
    if fmt == "named" or fmt == "generic":
        # Our own canonical schema (center_lon, center_lat, diameter_km).
        return load_generic_csv(
            path,
            lon_col="center_lon",
            lat_col="center_lat",
            diameter_col="diameter_km",
            source=path.stem,
        )
    raise typer.BadParameter(f"unknown reference format: {fmt}")


@app.command()
def main(
    detected: Path = typer.Option(Path("data/processed/craters.csv"), exists=True),
    reference: Path = typer.Option(
        Path("data/external/named_craters_mare_serenitatis.csv"), exists=True,
        help="Reference catalog (LU60645, Robbins 2018, generic CSV).",
    ),
    reference_format: str = typer.Option(
        "named", help="named | generic | robbins | lu60645",
    ),
    dem: Path = typer.Option(Path("data/interim/dem_roi.tif"), exists=True),
    config: Path = typer.Option(..., exists=True),
    alpha: float = typer.Option(
        0.50, help="Center distance tolerance (units of mean radius).",
    ),
    beta: float = typer.Option(
        0.50, help="Diameter ratio tolerance (relative).",
    ),
    method: str = typer.Option(
        "greedy", help="greedy | hungarian",
    ),
    min_diameter_km: float = typer.Option(
        0.0, help="Reference catalog filter: drop craters smaller than this.",
    ),
    out_metrics: Path = typer.Option(Path("results/metrics/metrics.json")),
    out_pairs: Path = typer.Option(Path("results/metrics/matched_pairs.csv")),
    out_fig: Path = typer.Option(Path("results/figures/fig12_overlay.png")),
    out_fig_zoom: Path = typer.Option(Path("results/figures/fig12_overlay_zoom.png")),
    zoom_lon_min: float = typer.Option(17.0),
    zoom_lon_max: float = typer.Option(19.0),
    zoom_lat_min: float = typer.Option(21.0),
    zoom_lat_max: float = typer.Option(23.0),
) -> None:
    """End-to-end evaluation: matcher + metrics + Fig. 12 overlay."""
    cfg = _load_config(config)
    region = str(cfg["roi"]["name"])

    # ---- ROI bounds from the DEM (authoritative) --------------------------
    with rasterio.open(dem) as src:
        bounds = src.bounds
    log.info(
        "ROI %s: lon=[%.3f, %.3f]  lat=[%.3f, %.3f]",
        region, bounds.left, bounds.right, bounds.bottom, bounds.top,
    )

    # ---- load reference catalog -------------------------------------------
    with stage_timer(log, f"load reference ({reference_format})"):
        ref_records_all = _load_reference(reference, reference_format)
    log.info("reference: %d records loaded from %s", len(ref_records_all), reference)

    ref_records = filter_to_roi(
        ref_records_all,
        lon_min=bounds.left, lon_max=bounds.right,
        lat_min=bounds.bottom, lat_max=bounds.top,
        min_diameter_km=min_diameter_km,
    )
    log.info(
        "reference: %d records inside ROI (>= %.2f km)", len(ref_records), min_diameter_km
    )

    # ---- load detections (our canonical schema) ---------------------------
    det_records_all = load_generic_csv(detected)
    det_records = filter_to_roi(
        det_records_all,
        lon_min=bounds.left, lon_max=bounds.right,
        lat_min=bounds.bottom, lat_max=bounds.top,
        min_diameter_km=min_diameter_km,
    )
    log.info("detections: %d / %d inside ROI (>= %.2f km)",
             len(det_records), len(det_records_all), min_diameter_km)

    det_lon, det_lat, det_diam = records_to_arrays(det_records)
    ref_lon, ref_lat, ref_diam = records_to_arrays(ref_records)

    # ---- match -------------------------------------------------------------
    mc = MatchConfig(alpha=alpha, beta=beta)
    log.info("matching: alpha=%.3f beta=%.3f method=%s", alpha, beta, method)
    with stage_timer(log, "match"):
        result = match_catalogs(
            det_lon, det_lat, det_diam,
            ref_lon, ref_lat, ref_diam,
            method=method, cfg=mc,
        )

    metrics = compute_metrics(result)
    log.info("[result]  %s", metrics.pretty())

    # ---- write metrics + matched pairs ------------------------------------
    out_metrics.parent.mkdir(parents=True, exist_ok=True)
    out_metrics.write_text(json.dumps({
        "region": region,
        "alpha": alpha, "beta": beta, "method": method,
        "min_diameter_km": min_diameter_km,
        "reference_file": str(reference),
        "reference_format": reference_format,
        "n_reference_in_roi": len(ref_records),
        "n_detected_in_roi": len(det_records),
        **metrics.as_dict(),
    }, indent=2))
    log.info("[ok] wrote %s", out_metrics)

    out_pairs.parent.mkdir(parents=True, exist_ok=True)
    with out_pairs.open("w") as f:
        f.write("det_id,ref_id,det_lon,det_lat,det_diam_km,"
                "ref_lon,ref_lat,ref_diam_km,distance_km,diam_ratio\n")
        for d, r in result.tp_pairs:
            dist = float(great_circle_distance_km(
                np.array([det_lon[d]]), np.array([det_lat[d]]),
                np.array([ref_lon[r]]), np.array([ref_lat[r]]),
            )[0])
            diam_ratio = abs(det_diam[d] - ref_diam[r]) / max(ref_diam[r], 1e-12)
            f.write(f"{det_records[d].crater_id},{ref_records[r].crater_id},"
                    f"{det_lon[d]:.6f},{det_lat[d]:.6f},{det_diam[d]:.4f},"
                    f"{ref_lon[r]:.6f},{ref_lat[r]:.6f},{ref_diam[r]:.4f},"
                    f"{dist:.4f},{diam_ratio:.4f}\n")
    log.info("[ok] wrote %s", out_pairs)

    # ---- Fig. 12 overlays --------------------------------------------------
    title = (f"{region}  D={metrics.detection_rate:.2f} "
             f"B={metrics.branching_factor:.2f} Q={metrics.quality:.2f}")

    with stage_timer(log, "render full Fig.12"):
        render_fig12(
            dem, detected_lon=det_lon, detected_lat=det_lat, detected_diam=det_diam,
            reference_lon=ref_lon, reference_lat=ref_lat, reference_diam=ref_diam,
            match_result=result, out_path=out_fig, title=title,
            min_diameter_km=min_diameter_km,
        )
    log.info("[ok] wrote %s", out_fig)

    with stage_timer(log, "render zoomed Fig.12"):
        render_fig12(
            dem, detected_lon=det_lon, detected_lat=det_lat, detected_diam=det_diam,
            reference_lon=ref_lon, reference_lat=ref_lat, reference_diam=ref_diam,
            match_result=result, out_path=out_fig_zoom,
            bbox=(zoom_lon_min, zoom_lon_max, zoom_lat_min, zoom_lat_max),
            title=title + "  [zoom]",
            min_diameter_km=min_diameter_km,
        )
    log.info("[ok] wrote %s", out_fig_zoom)


if __name__ == "__main__":
    app()
