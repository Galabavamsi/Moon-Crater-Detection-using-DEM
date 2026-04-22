"""High-level helpers that run the preprocessing pipeline on a chosen backend.

The functions in :mod:`lunar_craters.preprocess` are array-module-polymorphic
(see :mod:`lunar_craters.gpu.backend`) — pass a ``cupy.ndarray`` and the
computation stays on device. This module wraps those primitives in a
single :func:`run_preprocess_on_device` call so callers don't have to
juggle `to_device` / `to_host` themselves.

Why route through this module instead of calling the preprocess functions
directly with a cupy array?

* It centralises host ↔ device transfers, so we only pay the PCIe round
  trip *once* per input DEM (instead of once per stage).
* It wraps the work in a single ``device synchronize`` so the timer reports
  the *true* elapsed GPU time rather than the time to enqueue work.
* It returns plain ``numpy.ndarray`` outputs by default — the rest of the
  pipeline (rasterio writers, morphology, evaluation) does not know about
  cupy and never has to.

When the cuda backend isn't available, :func:`run_preprocess_on_device`
silently runs on CPU; this lets `scripts/run_preprocess.py --device auto`
do the right thing on any host.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from ..preprocess.positive_terrain import compute_positive_terrain
from ..preprocess.smoothing import mean_smooth
from ..preprocess.soa import compute_soa_pair
from .backend import Backend, cpu_backend, get_backend


@dataclass
class PreprocessOutputs:
    """Bundle of every per-stage raster the pipeline produces."""

    aspect: np.ndarray
    soa_obv: np.ndarray
    soa_rev: np.ndarray
    soa_corr: np.ndarray
    dem_smoothed: np.ndarray
    pt_diff: np.ndarray
    soa_mask: np.ndarray  # uint8
    pt_mask: np.ndarray  # uint8
    sp_mask: np.ndarray  # uint8
    backend_name: str


def run_preprocess_on_device(
    dem: np.ndarray,
    *,
    gx: float,
    gy: float,
    tau_soa: float,
    tau_pt: float,
    smooth_window: int = 3,
    aspect_smooth_window: int = 1,
    backend: Backend | str = "cpu",
) -> PreprocessOutputs:
    """Run aspect + SOA + smoothing + PT + threshold + AND fusion on ``backend``.

    Parameters
    ----------
    dem
        Host (numpy) DEM raster, ``float32`` or castable to it.
    gx, gy
        Grid spacing in metres (east-west, north-south).
    tau_soa
        SOA threshold (degrees). Pixels with ``soa_corr >= tau_soa`` enter
        the SOA mask.
    tau_pt
        Positive-terrain threshold (metres). Pixels with
        ``DEM - smoothed >= tau_pt`` enter the PT mask.
    smooth_window
        Square mean-filter window for the PT high-pass (paper § 2.2).
    aspect_smooth_window
        Optional pre-smoothing applied to the DEM *before* aspect/SOA.
        ``1`` disables, matching the literal paper text. See DECISIONS #0015
        for why we typically use ``5`` on 256 ppd inputs.
    backend
        Either a :class:`Backend` instance or a device string
        (``'cpu'``, ``'cuda'``, ``'auto'``).

    Returns
    -------
    PreprocessOutputs
        Bundle of host (numpy) arrays. Mask rasters are ``uint8`` to match
        the on-disk format used by ``run_preprocess.py``.
    """
    if isinstance(backend, str):
        backend = get_backend(backend)

    dem_dev = backend.to_device(dem.astype(np.float32, copy=False))

    if aspect_smooth_window > 1:
        dem_for_aspect = mean_smooth(dem_dev, window=aspect_smooth_window)
    else:
        dem_for_aspect = dem_dev

    aspect, soa_obv, soa_rev, soa_corr = compute_soa_pair(dem_for_aspect, gx, gy)
    pt_diff, pt_mask = compute_positive_terrain(
        dem_dev, threshold=tau_pt, window=smooth_window
    )
    dem_smoothed = mean_smooth(dem_dev, window=smooth_window)

    xp = backend.xp
    soa_mask = (soa_corr >= xp.float32(tau_soa)).astype(xp.uint8)
    pt_mask_u8 = pt_mask.astype(xp.uint8)
    sp_mask = (soa_mask & pt_mask_u8).astype(xp.uint8)

    backend.synchronize()

    h = backend.to_host
    return PreprocessOutputs(
        aspect=h(aspect),
        soa_obv=h(soa_obv),
        soa_rev=h(soa_rev),
        soa_corr=h(soa_corr),
        dem_smoothed=h(dem_smoothed),
        pt_diff=h(pt_diff),
        soa_mask=h(soa_mask),
        pt_mask=h(pt_mask_u8),
        sp_mask=h(sp_mask),
        backend_name=backend.name,
    )


def benchmark_pipeline(
    dem: np.ndarray,
    *,
    gx: float,
    gy: float,
    tau_soa: float,
    tau_pt: float,
    smooth_window: int = 3,
    aspect_smooth_window: int = 1,
    repeats: int = 3,
) -> dict[str, Any]:
    """Time the preprocessing pipeline on every available backend.

    Returns a dict like ``{'cpu': {...}, 'cuda': {...}}`` where each entry
    contains ``mean_s``, ``min_s``, ``repeats``, and a sample of the SOA
    output's mean (so the caller can sanity-check that all backends agree).

    Falls back to CPU-only when cuda is unavailable.
    """
    import time as _time

    from .backend import is_cuda_available

    devices = ["cpu"]
    if is_cuda_available():
        devices.append("cuda")

    out: dict[str, Any] = {}
    for dev in devices:
        backend = get_backend(dev)
        if backend.is_gpu:
            run_preprocess_on_device(
                dem,
                gx=gx,
                gy=gy,
                tau_soa=tau_soa,
                tau_pt=tau_pt,
                smooth_window=smooth_window,
                aspect_smooth_window=aspect_smooth_window,
                backend=backend,
            )
        times = []
        last = None
        for _ in range(repeats):
            t0 = _time.perf_counter()
            last = run_preprocess_on_device(
                dem,
                gx=gx,
                gy=gy,
                tau_soa=tau_soa,
                tau_pt=tau_pt,
                smooth_window=smooth_window,
                aspect_smooth_window=aspect_smooth_window,
                backend=backend,
            )
            times.append(_time.perf_counter() - t0)
        out[dev] = {
            "mean_s": float(np.mean(times)),
            "min_s": float(np.min(times)),
            "repeats": repeats,
            "soa_mean": float(np.nanmean(last.soa_corr)),  # type: ignore[union-attr]
            "sp_coverage": float(last.sp_mask.mean()),  # type: ignore[union-attr]
        }
    cpu_baseline = out.get("cpu", {}).get("mean_s")
    if cpu_baseline:
        for dev in devices:
            out[dev]["speedup_vs_cpu"] = cpu_baseline / out[dev]["mean_s"]
    return out


__all__ = [
    "PreprocessOutputs",
    "benchmark_pipeline",
    "cpu_backend",
    "get_backend",
    "run_preprocess_on_device",
]
