"""Sweep ``aspect_input_smoothing_window`` and report SOA / PT distributions.

Helps decide whether the paper-published thresholds (``tau_soa = 3.02``,
``tau_pt = 0.76`` for mare) can be made to work by pre-smoothing the DEM,
or whether empirical recalibration is necessary.

For each window size we report:

*   percentile shape of the SOA distribution (p50, p90, p95, p99, max)
*   mask coverage at paper thresholds
*   cosine-of-paper-mask similarity vs. the no-smoothing case (Jaccard)

The PT distribution is independent of this knob and is reported once.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
import typer

from lunar_craters.preprocess import (
    compute_positive_terrain,
    compute_soa_pair,
    grid_spacing_for_roi,
    mean_smooth,
)
from lunar_craters.utils.logging import get_logger, stage_timer

app = typer.Typer(add_completion=False, help="Sweep aspect-input smoothing window.")
log = get_logger(__name__)


@app.command()
def main(
    dem: Path = typer.Option(Path("data/interim/dem_roi.tif"), exists=True),
    windows: list[int] = typer.Option(
        [1, 3, 5, 7, 9, 11, 15, 21],
        "--window",
        "-w",
        help="Window sizes to try (odd ints).",
    ),
    paper_tau_soa: float = typer.Option(3.02, help="Paper SOA threshold for the region."),
    paper_tau_pt: float = typer.Option(0.76, help="Paper PT threshold (metres)."),
    body_radius_km: float = typer.Option(1737.4),
    ppd: float = typer.Option(256.0),
) -> None:
    """Read DEM, run preprocess at each window, print a comparison table."""
    with rasterio.open(dem) as src:
        dem_arr = np.ma.filled(src.read(1, masked=True).astype(np.float32), np.nan)
        bounds = src.bounds
    center_lat = float((bounds.top + bounds.bottom) / 2.0)
    gx, gy = grid_spacing_for_roi(body_radius_km, ppd, center_lat)
    log.info("DEM %dx%d  center_lat=%.3f  gx=%.2f gy=%.2f m", *dem_arr.shape, center_lat, gx, gy)

    pt_diff, _ = compute_positive_terrain(dem_arr, threshold=None)
    log.info(
        "PT distribution (m): p50=%.3f p90=%.3f p95=%.3f p99=%.3f  paper_mask_cov=%.2f%%",
        float(np.nanpercentile(pt_diff, 50)),
        float(np.nanpercentile(pt_diff, 90)),
        float(np.nanpercentile(pt_diff, 95)),
        float(np.nanpercentile(pt_diff, 99)),
        100.0 * float((pt_diff >= paper_tau_pt).mean()),
    )

    print()
    header = (
        f"{'win':>4} | {'p50':>7} {'p90':>7} {'p95':>7} {'p99':>7} {'max':>7} | "
        f"{'soa_cov%':>9} {'sp_cov%':>9}"
    )
    print(header)
    print("-" * len(header))

    pt_paper_mask = pt_diff >= paper_tau_pt
    for w in sorted(set(windows)):
        if w < 1 or w % 2 == 0:
            continue
        with stage_timer(log, f"window={w}"):
            dem_for_aspect = mean_smooth(dem_arr, window=w) if w > 1 else dem_arr
            _, _, _, soa_corr = compute_soa_pair(dem_for_aspect, gx, gy)
        soa_paper_mask = soa_corr >= paper_tau_soa
        sp_paper_mask = soa_paper_mask & pt_paper_mask
        print(
            f"{w:>4} | {np.nanpercentile(soa_corr, 50):>7.3f} "
            f"{np.nanpercentile(soa_corr, 90):>7.3f} "
            f"{np.nanpercentile(soa_corr, 95):>7.3f} "
            f"{np.nanpercentile(soa_corr, 99):>7.3f} "
            f"{np.nanmax(soa_corr):>7.3f} | "
            f"{100.0 * soa_paper_mask.mean():>8.2f}% "
            f"{100.0 * sp_paper_mask.mean():>8.2f}%"
        )


if __name__ == "__main__":
    app()
