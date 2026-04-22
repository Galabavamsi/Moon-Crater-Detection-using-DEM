from __future__ import annotations

import numpy as np
import pytest

from lunar_craters.preprocess.soa import (
    circular_difference,
    compute_soa,
    compute_soa_pair,
    reverse_dem,
)
from tests.fixtures.synthetic import SyntheticCrater, make_crater_dem


def test_circular_difference_basic_values() -> None:
    """Smallest signed angular distance, wrapped to [-180, 180].

    Note: the antipodal case (180 deg apart) is intrinsically ambiguous and
    can be returned as either +180 or -180; we compare on absolute value
    for those cases since downstream usage takes the magnitude in fx/fy.
    """
    a = np.array([10.0, 350.0, 180.0, 0.0, 270.0])
    b = np.array([20.0, 10.0,    0.0, 0.0, 90.0])
    expected_abs = np.array([10.0, 20.0, 180.0, 0.0, 180.0])
    expected_sign = np.array([-1, -1, 0, 0, 0])  # 0 = either sign acceptable
    out = circular_difference(a, b)
    assert np.allclose(np.abs(out), expected_abs, atol=1e-6)
    for s, o in zip(expected_sign, out, strict=True):
        if s != 0:
            assert np.sign(o) == s


def test_circular_difference_handles_wrap_at_zero() -> None:
    """5 deg minus 355 deg should be +10 (not -350)."""
    out = circular_difference(np.array([5.0]), np.array([355.0]))
    assert float(out[0]) == pytest.approx(10.0, abs=1e-6)


def test_circular_difference_zero_for_invalid_cells() -> None:
    """If either operand is the NODATA sentinel (-1), the diff is 0."""
    out = circular_difference(np.array([45.0, -1.0]), np.array([-1.0, 60.0]))
    assert np.all(out == 0.0)


def test_soa_zero_on_planar_slope() -> None:
    """A constant-aspect terrain (single tilt plane) has near-zero SOA everywhere."""
    rows, cols = 32, 32
    x = np.arange(cols, dtype=np.float32)
    dem = np.tile(-x, (rows, 1))  # uniform east-facing slope
    soa = compute_soa(dem, gx=1.0, gy=1.0)
    interior = soa[3:-3, 3:-3]
    # Aspect is constant, so the gradient of aspect is zero, so SOA must be ~0.
    assert float(np.max(interior)) < 1e-3


def test_soa_lights_up_crater_rim() -> None:
    """The rim of a synthetic crater produces a visible SOA ring."""
    dem = make_crater_dem(
        shape=(96, 96),
        craters=[SyntheticCrater(cx=48, cy=48, diameter=40, depth=300, rim_height=40)],
    )
    soa = compute_soa(dem, gx=10.0, gy=10.0)
    # SOA at the rim radius should clearly exceed SOA in the far-field.
    rim_soa = soa[48, 48 + 20]
    far_soa = soa[5, 5]
    assert float(rim_soa) > float(far_soa) + 1.0
    # And the rim SOA should be a reasonable angle in degrees.
    assert 0.5 < float(rim_soa) < 90.0


def test_reverse_dem_is_max_minus_dem() -> None:
    dem = np.array([[1.0, 2.0], [3.0, 4.0]], dtype=np.float32)
    rev = reverse_dem(dem)
    assert np.allclose(rev, 4.0 - dem)


def test_pre_smoothing_dem_reduces_soa_noise() -> None:
    """Pre-smoothing the DEM with a 3x3 mean filter must reduce SOA noise on
    a noisy planar slope (where the true SOA is zero).

    This regression test pins the policy decided in DECISIONS.md #0015:
    the run_preprocess.py pipeline applies an n x n mean filter to the DEM
    *before* the aspect / SOA stage to suppress aspect noise on near-flat
    terrain.  We verify here that the suppression is monotone in window size
    on a controlled noisy plane (where the true SOA is zero everywhere).
    """
    from lunar_craters.preprocess.smoothing import mean_smooth

    rng = np.random.default_rng(42)
    rows, cols = 64, 64
    x = np.arange(cols, dtype=np.float32)
    base = np.tile(-x, (rows, 1))                         # uniform east-facing tilt
    noisy = base + rng.normal(0, 0.5, base.shape).astype(np.float32)

    soa_raw = compute_soa(noisy, gx=10.0, gy=10.0)
    soa_3 = compute_soa(mean_smooth(noisy, 3), gx=10.0, gy=10.0)
    soa_5 = compute_soa(mean_smooth(noisy, 5), gx=10.0, gy=10.0)

    interior = np.s_[5:-5, 5:-5]
    p90_raw = float(np.percentile(soa_raw[interior], 90))
    p90_3 = float(np.percentile(soa_3[interior], 90))
    p90_5 = float(np.percentile(soa_5[interior], 90))
    assert p90_3 < p90_raw
    assert p90_5 < p90_3


def test_min_fusion_never_exceeds_either_input() -> None:
    """SOA_corr <= min(SOA_obv, SOA_rev) elementwise."""
    dem = make_crater_dem(
        shape=(64, 64),
        craters=[SyntheticCrater(cx=32, cy=32, diameter=24, depth=250, rim_height=30)],
    )
    _, soa_obv, soa_rev, soa_corr = compute_soa_pair(dem, gx=10.0, gy=10.0)
    assert np.all(soa_corr <= soa_obv + 1e-6)
    assert np.all(soa_corr <= soa_rev + 1e-6)
    assert np.allclose(soa_corr, np.minimum(soa_obv, soa_rev))
