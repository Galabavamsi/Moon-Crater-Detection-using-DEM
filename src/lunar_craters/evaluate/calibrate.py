"""Threshold sweep: maximise quality Q on a held-out reference catalog.

The sweep is *catalog-agnostic*: provide the reference (lon, lat, diameter)
arrays and the function will run the matcher at every (alpha, beta)
combination and rank parameter sets by Q (or any other metric).

Phase-4 calibration of the *full* pipeline (`tau_soa`, `tau_pt`,
`spur_iters`, `min_area`, ...) is implemented as a wrapper that calls
`run_preprocess.py` + `extract_craters.py` for each parameter set and
then scores the resulting craters.csv with this module.  See
`scripts/calibrate.py` for the orchestration.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .matcher import MatchConfig, match_catalogs
from .metrics import Metrics, compute_metrics


@dataclass
class SweepRow:
    alpha: float
    beta: float
    metrics: Metrics


def sweep_match_tolerances(
    det_lon, det_lat, det_diam,
    ref_lon, ref_lat, ref_diam,
    *,
    alphas: list[float] | None = None,
    betas: list[float] | None = None,
    method: str = "greedy",
) -> list[SweepRow]:
    """Sweep ``alpha`` x ``beta`` matching tolerances; return one row per cell.

    Useful to make sure the chosen (alpha, beta) lies on a plateau of
    similar Q rather than at a local maximum: fragile metric maxima are a
    sign that the matcher is doing too much of the work and the detector
    isn't actually that strong.
    """
    alphas = alphas or [0.25, 0.5, 0.75, 1.0]
    betas = betas or [0.25, 0.5, 0.75, 1.0]

    det_lon = np.asarray(det_lon, dtype=np.float64)
    det_lat = np.asarray(det_lat, dtype=np.float64)
    det_diam = np.asarray(det_diam, dtype=np.float64)
    ref_lon = np.asarray(ref_lon, dtype=np.float64)
    ref_lat = np.asarray(ref_lat, dtype=np.float64)
    ref_diam = np.asarray(ref_diam, dtype=np.float64)

    rows: list[SweepRow] = []
    for a in alphas:
        for b in betas:
            res = match_catalogs(
                det_lon, det_lat, det_diam,
                ref_lon, ref_lat, ref_diam,
                method=method, cfg=MatchConfig(alpha=a, beta=b),
            )
            rows.append(SweepRow(alpha=a, beta=b, metrics=compute_metrics(res)))
    return rows


def best_by_q(rows: list[SweepRow]) -> SweepRow:
    return max(rows, key=lambda r: r.metrics.quality)


def format_table(rows: list[SweepRow]) -> str:
    """Pretty-print a sweep table for the CLI."""
    header = (
        f"{'alpha':>6} {'beta':>6} | "
        f"{'TP':>5} {'FP':>5} {'FN':>5} | "
        f"{'D':>6} {'B':>7} {'Q':>6} {'P':>6} {'F1':>6}"
    )
    out = [header, "-" * len(header)]
    for r in rows:
        m = r.metrics
        out.append(
            f"{r.alpha:6.2f} {r.beta:6.2f} | "
            f"{m.tp:5d} {m.fp:5d} {m.fn:5d} | "
            f"{m.detection_rate:6.3f} {m.branching_factor:7.3f} "
            f"{m.quality:6.3f} {m.precision:6.3f} {m.f1:6.3f}"
        )
    return "\n".join(out)
