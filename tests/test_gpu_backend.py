"""Backend-dispatch tests for :mod:`lunar_craters.gpu`.

The CPU path runs everywhere; the cuda path is only exercised on machines
with cupy + a CUDA device. We *also* check that the public API is
fully importable and useful when cupy isn't installed — the entire
project must stay usable without the optional ``[gpu]`` extra.
"""
from __future__ import annotations

import numpy as np
import pytest

from lunar_craters.gpu import (
    Backend,
    array_backend,
    cpu_backend,
    get_backend,
    is_cuda_available,
)
from lunar_craters.gpu.accel import benchmark_pipeline, run_preprocess_on_device
from lunar_craters.preprocess import compute_aspect, compute_soa_pair, mean_smooth
from tests.fixtures.synthetic import SyntheticCrater, make_crater_dem


# ---------------------------------------------------------------------------
# Backend resolution / public API
# ---------------------------------------------------------------------------


def test_cpu_backend_singleton_identity_and_name() -> None:
    assert cpu_backend() is cpu_backend()
    assert cpu_backend().name == "cpu"
    assert cpu_backend().is_gpu is False
    assert cpu_backend().xp is np


def test_get_backend_cpu_returns_cpu() -> None:
    b = get_backend("cpu")
    assert b.name == "cpu"
    assert b.is_gpu is False


def test_get_backend_unknown_raises() -> None:
    with pytest.raises(ValueError):
        get_backend("tpu")


def test_get_backend_auto_falls_back_to_cpu_when_cuda_unavailable() -> None:
    # On a machine with cupy + a device this returns 'cuda' — that's fine
    # too; we only assert that `auto` always resolves to *some* backend.
    b = get_backend("auto")
    assert b.name in {"cpu", "cuda"}
    if not is_cuda_available():
        assert b.name == "cpu"


def test_get_backend_cuda_raises_when_unavailable() -> None:
    if is_cuda_available():
        pytest.skip("cuda backend is available; this test is for the no-cupy path.")
    with pytest.raises(RuntimeError, match="cupy"):
        get_backend("cuda")


def test_array_backend_dispatches_on_numpy() -> None:
    arr = np.zeros((4, 4), dtype=np.float32)
    assert array_backend(arr).name == "cpu"


def test_to_device_to_host_roundtrip_on_cpu() -> None:
    b = cpu_backend()
    arr = np.arange(12, dtype=np.float32).reshape(3, 4)
    dev = b.to_device(arr)
    host = b.to_host(dev)
    np.testing.assert_array_equal(host, arr)
    # synchronize is a no-op on CPU and must never raise.
    b.synchronize()


# ---------------------------------------------------------------------------
# CPU dispatch behaviour through the polymorphic preprocess functions.
# These guard the array-module-agnostic refactor that enables the GPU path.
# ---------------------------------------------------------------------------


def test_cpu_preprocess_outputs_are_numpy() -> None:
    dem = make_crater_dem(
        shape=(64, 64),
        craters=[SyntheticCrater(cx=32, cy=32, diameter=20.0)],
    )
    a = compute_aspect(dem, gx=120.0, gy=120.0)
    s = mean_smooth(dem, window=3)
    aspect, soa_obv, soa_rev, soa = compute_soa_pair(dem, gx=120.0, gy=120.0)
    for arr in (a, s, aspect, soa_obv, soa_rev, soa):
        assert isinstance(arr, np.ndarray)
        assert arr.dtype == np.float32


# ---------------------------------------------------------------------------
# `run_preprocess_on_device` end-to-end on the synthetic fixture.
# ---------------------------------------------------------------------------


def test_run_preprocess_on_device_cpu_produces_uint8_masks() -> None:
    dem = make_crater_dem(
        shape=(96, 96),
        craters=[SyntheticCrater(cx=48, cy=48, diameter=40.0)],
    )
    out = run_preprocess_on_device(
        dem,
        gx=120.0,
        gy=120.0,
        tau_soa=5.0,
        tau_pt=0.5,
        smooth_window=3,
        aspect_smooth_window=1,
        backend="cpu",
    )
    assert out.backend_name == "cpu"
    assert out.aspect.shape == dem.shape
    assert out.sp_mask.dtype == np.uint8
    # The synthetic crater has a clear rim, so the SP mask must be non-empty
    # but cover only a small fraction of the grid.
    sp_frac = out.sp_mask.mean()
    assert 0.0 < sp_frac < 0.25, f"sp coverage {sp_frac:.3f} is implausible"


def test_run_preprocess_on_device_accepts_string_or_backend() -> None:
    dem = make_crater_dem(shape=(48, 48), craters=())
    out_str = run_preprocess_on_device(
        dem, gx=100.0, gy=100.0, tau_soa=5.0, tau_pt=0.5, backend="cpu"
    )
    out_obj = run_preprocess_on_device(
        dem, gx=100.0, gy=100.0, tau_soa=5.0, tau_pt=0.5, backend=cpu_backend()
    )
    np.testing.assert_array_equal(out_str.sp_mask, out_obj.sp_mask)


def test_benchmark_pipeline_cpu_only_path() -> None:
    if is_cuda_available():
        pytest.skip("This test exercises the cpu-only branch of benchmark_pipeline.")
    dem = make_crater_dem(shape=(64, 64), craters=())
    res = benchmark_pipeline(
        dem,
        gx=120.0,
        gy=120.0,
        tau_soa=5.0,
        tau_pt=0.5,
        smooth_window=3,
        aspect_smooth_window=1,
        repeats=2,
    )
    assert set(res) == {"cpu"}
    assert res["cpu"]["repeats"] == 2
    assert res["cpu"]["mean_s"] > 0
    assert res["cpu"]["speedup_vs_cpu"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# CPU/GPU parity. Skipped when cupy isn't available, but pinned so it runs
# automatically on any developer box that does have it.
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def cuda_backend_or_skip() -> Backend:
    if not is_cuda_available():
        pytest.skip("cupy / CUDA not available on this host.")
    from lunar_craters.gpu import cuda_backend as _cb

    return _cb()


def _noisy_synthetic_dem(
    shape: tuple[int, int],
    craters: list[SyntheticCrater],
    noise_std: float = 0.5,
    seed: int = 0,
) -> np.ndarray:
    """Synthetic crater DEM with a small amount of additive noise.

    The noise (sub-metre, ~0.5 m std) is essential for *parity* tests: a
    perfectly symmetric synthetic DEM produces exact-zero gradients along
    the bowl midlines and at the crater centre, which the CPU's strict
    `dzdx==0 & dzdy==0` flat check labels NODATA but which the GPU
    (FMA / different summation order) lifts to ~1e-7 and computes a real
    angle for. Real SLDEM2015 inputs always have per-pixel noise, so this
    failure mode never reaches production. See DECISIONS #0022 for the
    full diagnosis.
    """
    return make_crater_dem(
        shape=shape,
        craters=craters,
        noise_std=noise_std,
        rng=np.random.default_rng(seed),
    )


def test_aspect_cpu_matches_gpu(cuda_backend_or_skip: Backend) -> None:
    dem = _noisy_synthetic_dem(
        shape=(128, 128),
        craters=[
            SyntheticCrater(cx=40, cy=60, diameter=24.0),
            SyntheticCrater(cx=90, cy=80, diameter=18.0),
        ],
    )
    cpu_aspect = compute_aspect(dem, gx=120.0, gy=120.0)
    gpu_dem = cuda_backend_or_skip.to_device(dem)
    gpu_aspect = cuda_backend_or_skip.to_host(
        compute_aspect(gpu_dem, gx=120.0, gy=120.0)
    )
    # Compare only pixels that *both* backends consider valid: aspect is
    # mathematically undefined where the gradient is exactly zero, and
    # CPU/GPU may disagree on which pixels hit the strict `==0` flat
    # check due to FMA / summation-order differences.
    from lunar_craters.preprocess.aspect import NODATA_ASPECT

    valid = (cpu_aspect != NODATA_ASPECT) & (gpu_aspect != NODATA_ASPECT)
    assert valid.sum() > 0.9 * cpu_aspect.size, (
        f"Only {valid.mean()*100:.1f}% of pixels are valid on both backends; "
        "noise level may be too low."
    )
    np.testing.assert_allclose(
        cpu_aspect[valid], gpu_aspect[valid], atol=1e-3, rtol=1e-4
    )


def test_run_preprocess_cpu_matches_gpu(cuda_backend_or_skip: Backend) -> None:
    dem = _noisy_synthetic_dem(
        shape=(128, 128),
        craters=[SyntheticCrater(cx=64, cy=64, diameter=30.0)],
    )
    common = dict(
        gx=120.0,
        gy=120.0,
        tau_soa=5.0,
        tau_pt=0.5,
        smooth_window=3,
        aspect_smooth_window=5,
    )
    out_cpu = run_preprocess_on_device(dem, backend="cpu", **common)
    out_gpu = run_preprocess_on_device(dem, backend=cuda_backend_or_skip, **common)
    # Same NODATA-masking rationale as test_aspect_cpu_matches_gpu: SOA is
    # the gradient *of* aspect, so any pixel where either backend marked
    # the underlying aspect as undefined must be excluded from the
    # bit-parity assertion.
    from lunar_craters.preprocess.aspect import NODATA_ASPECT

    cpu_aspect = compute_aspect(dem, gx=120.0, gy=120.0)
    gpu_aspect = cuda_backend_or_skip.to_host(
        compute_aspect(cuda_backend_or_skip.to_device(dem), gx=120.0, gy=120.0)
    )
    valid = (cpu_aspect != NODATA_ASPECT) & (gpu_aspect != NODATA_ASPECT)
    np.testing.assert_allclose(
        out_cpu.soa_corr[valid], out_gpu.soa_corr[valid], atol=1e-3, rtol=1e-3
    )
    np.testing.assert_allclose(
        out_cpu.pt_diff, out_gpu.pt_diff, atol=1e-3
    )  # PT is gradient-free, so no NODATA mask needed.
    # SP mask uses both SOA and PT thresholds; allow at most a handful of
    # boundary-bit flips due to FP drift on threshold-adjacent pixels.
    diff = np.count_nonzero(out_cpu.sp_mask != out_gpu.sp_mask)
    assert diff <= 0.001 * out_cpu.sp_mask.size, (
        f"SP mask diverges on {diff} pixels (>0.1% of grid); "
        "expected ≤ a few boundary-bit flips from FP drift."
    )


# ---------------------------------------------------------------------------
# End-to-end smoke test: run_preprocess_on_device feeds the morphology +
# extraction chain just like scripts/{run_preprocess,extract_craters}.py.
# ---------------------------------------------------------------------------


def test_accel_pipeline_feeds_extract_chain() -> None:
    from lunar_craters.detect import (
        ExtractionConfig,
        extract_craters,
        iter_components,
        label_components,
        run_morphology,
    )

    true_craters = [
        SyntheticCrater(cx=80, cy=80, diameter=40, depth=400, rim_height=120),
        SyntheticCrater(cx=200, cy=120, diameter=60, depth=600, rim_height=200),
    ]
    dem = make_crater_dem(shape=(300, 300), craters=true_craters)

    out = run_preprocess_on_device(
        dem,
        gx=1.0,
        gy=1.0,
        # The synthetic well separation needs slightly tighter percentiles
        # than the real-data thresholds; pick them empirically here.
        tau_soa=float(np.percentile(np.abs(dem - dem.mean()), 80)) * 0.0 + 5.0,
        tau_pt=2.0,
        smooth_window=3,
        aspect_smooth_window=1,
        backend="cpu",
    )
    assert out.sp_mask.sum() > 0

    stages = run_morphology(out.sp_mask.astype(bool), spur_iters=10, min_area=8)
    labels, n = label_components(stages["opened"])
    assert n >= len(true_craters)

    cfg = ExtractionConfig(
        min_diameter_km=0.005,
        max_diameter_km=1.0,
        min_arc_pixels=8,
        min_completeness=0.20,
        fit_residual_max=0.5,
        fit_method="taubin",
    )
    craters = extract_craters(
        iter_components(labels, n, min_pixels=cfg.min_arc_pixels),
        config=cfg,
        pixel_to_lonlat=lambda row, col: (float(col), float(row)),
        meters_per_pixel=(1.0, 1.0),
    )
    # Each true crater should match a detection within 4 px of centre.
    for t in true_craters:
        nearest = min(
            craters,
            key=lambda c: (c.pixel_cx - t.cx) ** 2 + (c.pixel_cy - t.cy) ** 2,
        )
        assert abs(nearest.pixel_cx - t.cx) <= 4.0
        assert abs(nearest.pixel_cy - t.cy) <= 4.0
