from __future__ import annotations

import numpy as np
import pytest

from lunar_craters.detect.circle_fit import (
    fit_circle,
    fit_kasa,
    fit_ransac,
    fit_taubin,
)


def _circle_points(cx: float, cy: float, r: float, n: int = 64,
                   noise: float = 0.0, arc_frac: float = 1.0,
                   rng: np.random.Generator | None = None) -> np.ndarray:
    rng = rng or np.random.default_rng(0)
    t = np.linspace(0.0, 2 * np.pi * arc_frac, n, endpoint=False)
    x = cx + r * np.cos(t)
    y = cy + r * np.sin(t)
    if noise > 0:
        x += rng.normal(0, noise, size=n)
        y += rng.normal(0, noise, size=n)
    return np.column_stack([x, y])


@pytest.mark.parametrize("estimator", [fit_kasa, fit_taubin])
def test_perfect_circle_recovers_exactly(estimator) -> None:
    pts = _circle_points(10.0, -3.5, 7.0, n=24)
    fit = estimator(pts)
    assert fit.cx == pytest.approx(10.0, abs=1e-6)
    assert fit.cy == pytest.approx(-3.5, abs=1e-6)
    assert fit.radius == pytest.approx(7.0, abs=1e-6)
    assert fit.residual < 1e-6


def test_taubin_handles_partial_arc_better_than_kasa() -> None:
    """On a noisy short arc, Taubin's radius should be less biased than Kasa's."""
    pts = _circle_points(0.0, 0.0, 50.0, n=40, noise=0.5, arc_frac=0.4,
                         rng=np.random.default_rng(123))
    k = fit_kasa(pts)
    t = fit_taubin(pts)
    err_kasa = abs(k.radius - 50.0)
    err_taubin = abs(t.radius - 50.0)
    # Both should be reasonable; Taubin must be at least as good as Kasa.
    assert err_taubin <= err_kasa + 0.5


def test_ransac_recovers_circle_with_outliers() -> None:
    """RANSAC should recover the true circle in the presence of 30% outliers."""
    rng = np.random.default_rng(7)
    inliers = _circle_points(20.0, 15.0, 12.0, n=80, noise=0.3, rng=rng)
    outliers = rng.uniform(-30, 60, size=(40, 2))
    pts = np.vstack([inliers, outliers])
    rng.shuffle(pts)
    fit = fit_ransac(pts, inlier_distance=1.0, n_iterations=300, rng=rng)
    assert fit.cx == pytest.approx(20.0, abs=0.5)
    assert fit.cy == pytest.approx(15.0, abs=0.5)
    assert fit.radius == pytest.approx(12.0, abs=0.5)
    assert fit.inlier_mask is not None
    assert fit.inlier_mask.sum() >= 60   # mostly the true inliers


def test_fit_circle_dispatcher() -> None:
    pts = _circle_points(0.0, 0.0, 5.0, n=20)
    for m in ("kasa", "taubin", "ransac"):
        fit = fit_circle(pts, method=m)
        assert fit.method == m
        assert fit.radius == pytest.approx(5.0, abs=0.05)


def test_invalid_input_raises() -> None:
    with pytest.raises(ValueError):
        fit_kasa(np.zeros((2, 2)))   # too few points
    with pytest.raises(ValueError):
        fit_taubin(np.zeros((10, 3)))   # wrong shape
