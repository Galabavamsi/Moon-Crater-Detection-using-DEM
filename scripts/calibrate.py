"""Threshold sweep against a reference catalog.

Two sweep modes:

1.  **--mode tolerances**: hold the *detected* catalog fixed and sweep the
    matcher tolerances (alpha, beta).  Cheap; useful to verify the chosen
    tolerances sit on a plateau.
2.  **--mode pipeline**: re-run the full preprocess + extract pipeline at
    each (tau_soa, tau_pt, spur_iters, min_area) combination and score the
    output catalog.  Expensive; meant for end-of-project calibration once
    you have a dense reference catalog (Robbins / LU60645).

Pipeline mode runs the existing CLIs as subprocesses so each sweep cell
is fully reproducible from the saved configs.
"""
from __future__ import annotations

import csv
import itertools
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import rasterio
import typer
import yaml

from lunar_craters.evaluate import (
    filter_to_roi,
    format_table,
    load_generic_csv,
    load_lu60645,
    load_robbins_2018,
    records_to_arrays,
    sweep_match_tolerances,
)
from lunar_craters.utils.logging import get_logger, stage_timer

app = typer.Typer(add_completion=False)
log = get_logger(__name__)


def _load_reference(path: Path, fmt: str):
    if fmt == "robbins":
        return load_robbins_2018(path)
    if fmt == "lu60645":
        return load_lu60645(path)
    return load_generic_csv(path)


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open() as f:
        return yaml.safe_load(f)


def _deep_merge(base, over):
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


# ---------------------------------------------------------------------------
# Mode 1: tolerance sweep
# ---------------------------------------------------------------------------


@app.command("tolerances")
def cmd_tolerances(
    detected: Path = typer.Option(Path("data/processed/craters.csv"), exists=True),
    reference: Path = typer.Option(..., exists=True),
    reference_format: str = typer.Option("named"),
    dem: Path = typer.Option(Path("data/interim/dem_roi.tif"), exists=True),
    min_diameter_km: float = typer.Option(0.0),
    method: str = typer.Option("greedy"),
    out_csv: Path = typer.Option(Path("results/metrics/sweep_tolerances.csv")),
) -> None:
    """Sweep alpha x beta with the detected catalog held fixed."""
    with rasterio.open(dem) as ds:
        bounds = ds.bounds

    ref = filter_to_roi(
        _load_reference(reference, reference_format),
        lon_min=bounds.left, lon_max=bounds.right,
        lat_min=bounds.bottom, lat_max=bounds.top,
        min_diameter_km=min_diameter_km,
    )
    det = filter_to_roi(
        load_generic_csv(detected),
        lon_min=bounds.left, lon_max=bounds.right,
        lat_min=bounds.bottom, lat_max=bounds.top,
        min_diameter_km=min_diameter_km,
    )
    log.info("ref=%d det=%d (>= %.2f km)", len(ref), len(det), min_diameter_km)

    rl, ra, rd = records_to_arrays(ref)
    dl, da, dd = records_to_arrays(det)

    rows = sweep_match_tolerances(
        dl, da, dd, rl, ra, rd,
        alphas=[0.25, 0.5, 0.75, 1.0, 1.5],
        betas=[0.25, 0.5, 0.75, 1.0, 2.0],
        method=method,
    )
    print(format_table(rows))

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w") as f:
        w = csv.writer(f)
        w.writerow(["alpha", "beta", "tp", "fp", "fn", "D", "B", "Q", "P", "R", "F1"])
        for r in rows:
            m = r.metrics
            w.writerow([r.alpha, r.beta, m.tp, m.fp, m.fn,
                        m.detection_rate, m.branching_factor, m.quality,
                        m.precision, m.recall, m.f1])
    log.info("[ok] wrote %s", out_csv)


# ---------------------------------------------------------------------------
# Mode 2: pipeline sweep (expensive)
# ---------------------------------------------------------------------------


def _run_subprocess(cmd: list[str], *, cell_id: str, stage: str) -> None:
    """Run a child process and surface stderr on failure.

    The default ``subprocess.run(..., check=True, capture_output=True)``
    swallows stderr inside the ``CalledProcessError``, which makes a
    216-cell sweep that crashes on cell 0 effectively un-debuggable: the
    user sees only the *outer* traceback in ``calibrate.py``, not the
    actual error from ``run_preprocess.py``. Capture, then on failure
    re-raise with the child's stderr inlined.
    """
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        log.error(
            "[%s] %s failed (exit %d)\n--- stdout ---\n%s\n--- stderr ---\n%s",
            cell_id, stage, proc.returncode, proc.stdout, proc.stderr,
        )
        raise subprocess.CalledProcessError(
            proc.returncode, cmd, output=proc.stdout, stderr=proc.stderr,
        )


@app.command("pipeline")
def cmd_pipeline(
    base_config: Path = typer.Option(Path("configs/mare.yaml"), exists=True),
    reference: Path = typer.Option(..., exists=True),
    reference_format: str = typer.Option("robbins"),
    dem_tif: Path = typer.Option(Path("data/interim/dem_roi.tif"), exists=True),
    tau_soa_grid: list[float] = typer.Option(
        [16.0, 20.0, 24.0, 28.0],
        "--tau-soa", "-s",
    ),
    tau_pt_grid: list[float] = typer.Option(
        [1.0, 1.5, 2.0, 2.5],
        "--tau-pt", "-p",
    ),
    spur_iters_grid: list[int] = typer.Option([3, 5, 8]),
    min_area_grid: list[int] = typer.Option([8, 16, 32]),
    aspect_smooth_window_grid: list[int] = typer.Option(
        [5],
        "--aspect-smooth-window", "-w",
        help=(
            "Pre-aspect mean-filter window(s) to sweep. Pass multiple times "
            "to add to the grid (e.g. -w 3 -w 5 -w 7). 1 = disable. "
            "Larger windows trade small-crater fidelity for noise suppression; "
            "see DECISIONS #0015 / #0022 for the diagnostic."
        ),
    ),
    alpha: float = typer.Option(0.5),
    beta: float = typer.Option(0.5),
    min_diameter_km: float = typer.Option(0.0),
    work_dir: Path = typer.Option(Path("results/calibration")),
    keep_intermediates: bool = typer.Option(False),
) -> None:
    """Re-run the full pipeline at each parameter cell and score it.

    Each cell writes its outputs to ``work_dir/cell_NNN/`` and a final
    leaderboard CSV is appended at ``work_dir/leaderboard.csv``.
    """
    base_cfg = _load_yaml(base_config)
    work_dir.mkdir(parents=True, exist_ok=True)

    leaderboard = work_dir / "leaderboard.csv"
    if not leaderboard.exists():
        leaderboard.write_text(
            "cell,tau_soa,tau_pt,spur_iters,min_area,asw,"
            "n_detected,tp,fp,fn,D,B,Q,P,R,F1\n"
        )

    grid = list(itertools.product(
        tau_soa_grid, tau_pt_grid, spur_iters_grid, min_area_grid,
        aspect_smooth_window_grid,
    ))
    log.info("sweeping %d cells", len(grid))

    for idx, (ts, tp, si, ma, asw) in enumerate(grid):
        cell_id = (
            f"cell_{idx:03d}_soa{ts:g}_pt{tp:g}"
            f"_spur{si}_area{ma}_asw{asw}"
        )
        cell_dir = work_dir / cell_id
        cell_dir.mkdir(parents=True, exist_ok=True)

        # ---- per-cell config ----
        # Rebase any `extends:` path to an absolute one *before* writing the
        # cell config. Without this, the per-cell file still says
        # `extends: default.yaml`, which `run_preprocess.py` resolves
        # relative to the cell directory — where default.yaml does not
        # exist. Using an absolute path keeps each cell config fully
        # self-contained and movable.
        cfg = _deep_merge(base_cfg, {
            "preprocess": {"aspect_input_smoothing_window": int(asw)},
            "thresholds": {"tau_soa": float(ts), "tau_pt": float(tp)},
            "morphology": {"spur_iters": int(si), "min_area": int(ma)},
        })
        if "extends" in cfg:
            cfg["extends"] = str(
                (base_config.parent / cfg["extends"]).resolve()
            )
        cfg_path = cell_dir / "config.yaml"
        cfg_path.write_text(yaml.safe_dump(cfg))

        with stage_timer(log, f"[{cell_id}] preprocess+extract"):
            interim = cell_dir / "interim"
            interim.mkdir(exist_ok=True)
            shutil.copy(dem_tif, interim / "dem_roi.tif")
            _run_subprocess([
                sys.executable, "scripts/run_preprocess.py",
                "--dem", str(interim / "dem_roi.tif"),
                "--config", str(cfg_path),
                "--out-dir", str(interim),
            ], cell_id=cell_id, stage="run_preprocess")
            craters_csv = cell_dir / "craters.csv"
            _run_subprocess([
                sys.executable, "scripts/extract_craters.py",
                "--sp-mask", str(interim / "sp_mask.tif"),
                "--dem", str(interim / "dem_roi.tif"),
                "--config", str(cfg_path),
                "--out-csv", str(craters_csv),
                "--out-geojson", str(cell_dir / "craters.geojson"),
                "--no-write-intermediates",
            ], cell_id=cell_id, stage="extract_craters")

        # ---- score this cell ----
        with rasterio.open(dem_tif) as ds:
            bounds = ds.bounds
        ref = filter_to_roi(
            _load_reference(reference, reference_format),
            lon_min=bounds.left, lon_max=bounds.right,
            lat_min=bounds.bottom, lat_max=bounds.top,
            min_diameter_km=min_diameter_km,
        )
        det = filter_to_roi(
            load_generic_csv(craters_csv),
            lon_min=bounds.left, lon_max=bounds.right,
            lat_min=bounds.bottom, lat_max=bounds.top,
            min_diameter_km=min_diameter_km,
        )
        rl, ra, rd = records_to_arrays(ref)
        dl, da, dd = records_to_arrays(det)
        from lunar_craters.evaluate.matcher import MatchConfig as _MC
        from lunar_craters.evaluate.matcher import match_catalogs as _match
        from lunar_craters.evaluate.metrics import compute_metrics as _comp
        res = _match(dl, da, dd, rl, ra, rd, method="greedy",
                     cfg=_MC(alpha=alpha, beta=beta))
        m = _comp(res)
        log.info("[%s] n_det=%d  %s", cell_id, len(det), m.pretty())

        with leaderboard.open("a") as f:
            f.write(
                f"{cell_id},{ts},{tp},{si},{ma},{asw},{len(det)},"
                f"{m.tp},{m.fp},{m.fn},"
                f"{m.detection_rate:.6g},{m.branching_factor:.6g},"
                f"{m.quality:.6g},{m.precision:.6g},{m.recall:.6g},{m.f1:.6g}\n"
            )

        if not keep_intermediates:
            shutil.rmtree(cell_dir / "interim", ignore_errors=True)

    log.info("[ok] sweep done; leaderboard at %s", leaderboard)


if __name__ == "__main__":
    app()
