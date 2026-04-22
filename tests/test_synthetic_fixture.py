"""Smoke tests for the synthetic crater DEM fixture."""
from __future__ import annotations

import numpy as np
import pytest

from tests.fixtures.synthetic import SyntheticCrater, make_crater_dem


def test_flat_dem_when_no_craters() -> None:
    dem = make_crater_dem(shape=(64, 64), base_elevation=1.0)
    assert dem.shape == (64, 64)
    assert dem.dtype == np.float32
    assert np.all(dem == np.float32(1.0))


def test_single_crater_bowl_center_is_lowest() -> None:
    """The bowl center must be deeper than the base elevation."""
    dem = make_crater_dem(
        shape=(128, 128),
        craters=[SyntheticCrater(cx=64, cy=64, diameter=40, depth=200, rim_height=0)],
        base_elevation=0.0,
    )
    # Center is the minimum elevation.
    center = dem[64, 64]
    assert float(center) < -150.0  # ~depth at the crater centroid (Gaussian peak)
    # A far-field corner pixel should be at baseline to within floating-point noise.
    assert float(dem[0, 0]) == pytest.approx(0.0, abs=1e-6)


def test_rim_bulge_exceeds_baseline() -> None:
    """A Gaussian-rim crater produces a positive ring of elevation at ~R."""
    dem = make_crater_dem(
        shape=(128, 128),
        craters=[SyntheticCrater(cx=64, cy=64, diameter=40, depth=0, rim_height=50)],
        base_elevation=0.0,
    )
    # A pixel on the rim radius (R = 20) must be clearly above baseline.
    rim_pixel = dem[64, 64 + 20]
    assert float(rim_pixel) > 20.0
