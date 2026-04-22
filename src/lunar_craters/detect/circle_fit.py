"""Circle fitting on 2-D point sets.

Three estimators are provided behind a single API:

* :func:`fit_kasa`    — Algebraic least squares (Kasa 1976). Closed form,
  fastest, biased toward small radii when arcs are short.
* :func:`fit_taubin`  — Taubin (1991) algebraic fit with normalized
  curvature; significantly less biased than Kasa, also closed form.
* :func:`fit_ransac`  — RANSAC over Taubin (or Kasa) with 3-point seeds;
  robust to outliers, suited for noisy, broken arcs.

All estimators take an array of shape ``(N, 2)`` (columns are
``[col_x, row_y]`` — the order doesn't matter for the geometry, but the
caller must be consistent) and return a :class:`CircleFit`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

FitMethod = Literal["kasa", "taubin", "ransac"]


@dataclass
class CircleFit:
    """Result of a 2-D circle fit.

    Attributes
    ----------
    cx, cy
        Centre coordinates in the input space.
    radius
        Fitted radius in the input space.
    residual
        RMS distance from the input points to the fitted circle (same units
        as ``radius``).
    n_points
        Number of points used (after RANSAC outlier rejection if applicable).
    method
        Name of the estimator that produced the fit.
    inlier_mask
        For RANSAC, the boolean mask of inliers.  ``None`` for closed-form fits.
    """

    cx: float
    cy: float
    radius: float
    residual: float
    n_points: int
    method: FitMethod
    inlier_mask: np.ndarray | None = None


# ----------------------------------------------------------------------------
# Kasa
# ----------------------------------------------------------------------------


def fit_kasa(points: np.ndarray) -> CircleFit:
    """Algebraic least-squares circle fit (Kasa 1976)."""
    pts = _validate_points(points, min_n=3)
    x = pts[:, 0]
    y = pts[:, 1]
    A = np.column_stack([2.0 * x, 2.0 * y, np.ones_like(x)])
    b = x * x + y * y
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    cx, cy, c0 = sol
    r2 = c0 + cx * cx + cy * cy
    if r2 <= 0:
        radius = 0.0
    else:
        radius = float(np.sqrt(r2))
    residual = _rms_residual(x, y, cx, cy, radius)
    return CircleFit(float(cx), float(cy), radius, residual, len(pts), "kasa")


# ----------------------------------------------------------------------------
# Taubin
# ----------------------------------------------------------------------------


def fit_taubin(points: np.ndarray) -> CircleFit:
    """Taubin (1991) algebraic circle fit.

    Implements the closed-form normalised algebraic fit that solves

        min sum_i (x_i^2 + y_i^2 - 2 a x_i - 2 b y_i + d)^2
        s.t. (4 a^2 + 4 b^2 - 4 d) * mean(x^2 + y^2) = const.

    Following Chernov & Lesort (2005) — eigenvector of the smallest
    eigenvalue of a small generalised problem.  Works gracefully on partial
    arcs which is exactly our use case.
    """
    pts = _validate_points(points, min_n=3)
    x = pts[:, 0].astype(np.float64)
    y = pts[:, 1].astype(np.float64)
    n = len(pts)

    xm = x.mean()
    ym = y.mean()
    u = x - xm
    v = y - ym
    z = u * u + v * v
    zm = z.mean()

    # Build moments
    Suu = (u * u).sum()
    Svv = (v * v).sum()
    Suv = (u * v).sum()
    Suuu = (u * u * u).sum()
    Svvv = (v * v * v).sum()
    Suvv = (u * v * v).sum()
    Svuu = (v * u * u).sum()

    # Normal equations (Chernov-Pratt parameterisation)
    A = np.array([[Suu, Suv], [Suv, Svv]])
    b = 0.5 * np.array([Suuu + Suvv, Svvv + Svuu])
    try:
        uc, vc = np.linalg.solve(A, b)
    except np.linalg.LinAlgError:
        return fit_kasa(pts)

    cx = uc + xm
    cy = vc + ym
    r2 = uc * uc + vc * vc + zm
    radius = float(np.sqrt(r2)) if r2 > 0 else 0.0
    residual = _rms_residual(x, y, cx, cy, radius)
    return CircleFit(float(cx), float(cy), radius, residual, int(n), "taubin")


# ----------------------------------------------------------------------------
# RANSAC
# ----------------------------------------------------------------------------


def fit_ransac(
    points: np.ndarray,
    *,
    inlier_distance: float = 1.5,
    n_iterations: int = 200,
    min_inliers_frac: float = 0.5,
    refit: FitMethod = "taubin",
    rng: np.random.Generator | None = None,
) -> CircleFit:
    """RANSAC circle fit with optional Taubin/Kasa refit on the inliers.

    Parameters
    ----------
    points
        ``(N, 2)`` array of points.
    inlier_distance
        Maximum perpendicular distance (in input units, typically pixels)
        for a point to be counted as an inlier.
    n_iterations
        Number of random 3-point hypotheses to try.
    min_inliers_frac
        Stop early once a hypothesis exceeds this fraction of total points.
    refit
        Estimator to re-fit on the best inlier set.
    rng
        Optional numpy generator for reproducibility.
    """
    pts = _validate_points(points, min_n=3)
    n = len(pts)
    rng = rng or np.random.default_rng(0)

    best_inliers = np.zeros(n, dtype=bool)
    best_count = 0

    for _ in range(n_iterations):
        idx = rng.choice(n, size=3, replace=False)
        try:
            cx, cy, r = _circle_through_three_points(pts[idx])
        except ValueError:
            continue
        if r <= 0 or not np.isfinite(r):
            continue
        d = np.abs(np.hypot(pts[:, 0] - cx, pts[:, 1] - cy) - r)
        inliers = d <= inlier_distance
        n_in = int(inliers.sum())
        if n_in > best_count:
            best_count = n_in
            best_inliers = inliers
            if n_in >= min_inliers_frac * n:
                break

    if best_count < 3:
        # Degenerate — fall back to Taubin on all points
        fit = fit_taubin(pts)
        fit.method = "ransac"
        return fit

    inlier_pts = pts[best_inliers]
    if refit == "kasa":
        fit = fit_kasa(inlier_pts)
    else:
        fit = fit_taubin(inlier_pts)
    fit.method = "ransac"
    fit.inlier_mask = best_inliers
    fit.n_points = best_count
    return fit


# ----------------------------------------------------------------------------
# Dispatcher
# ----------------------------------------------------------------------------


def fit_circle(points: np.ndarray, method: FitMethod = "taubin", **kwargs) -> CircleFit:
    """Single entry point — dispatch to the requested estimator."""
    if method == "kasa":
        return fit_kasa(points)
    if method == "taubin":
        return fit_taubin(points)
    if method == "ransac":
        return fit_ransac(points, **kwargs)
    raise ValueError(f"unknown fit method: {method}")


# ----------------------------------------------------------------------------
# Internals
# ----------------------------------------------------------------------------


def _validate_points(points: np.ndarray, *, min_n: int) -> np.ndarray:
    arr = np.asarray(points, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[1] != 2:
        raise ValueError(f"points must have shape (N, 2), got {arr.shape}")
    if len(arr) < min_n:
        raise ValueError(f"need at least {min_n} points, got {len(arr)}")
    return arr


def _rms_residual(x: np.ndarray, y: np.ndarray, cx: float, cy: float, r: float) -> float:
    if r == 0.0:
        return float("inf")
    d = np.hypot(x - cx, y - cy) - r
    return float(np.sqrt(np.mean(d * d)))


def _circle_through_three_points(p: np.ndarray) -> tuple[float, float, float]:
    """Return ``(cx, cy, r)`` of the circle through three non-collinear points."""
    (x1, y1), (x2, y2), (x3, y3) = p
    a = x1 - x2
    b = y1 - y2
    c = x1 - x3
    d = y1 - y3
    e = ((x1 * x1 - x2 * x2) + (y1 * y1 - y2 * y2)) / 2.0
    f = ((x1 * x1 - x3 * x3) + (y1 * y1 - y3 * y3)) / 2.0
    det = a * d - b * c
    if abs(det) < 1e-12:
        raise ValueError("collinear three-point sample")
    cx = (d * e - b * f) / det
    cy = (a * f - c * e) / det
    r = float(np.hypot(x1 - cx, y1 - cy))
    return float(cx), float(cy), r
