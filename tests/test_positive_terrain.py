from __future__ import annotations

import numpy as np

from lunar_craters.preprocess.positive_terrain import compute_positive_terrain
from tests.fixtures.synthetic import SyntheticCrater, make_crater_dem


def test_pt_zero_on_flat_dem() -> None:
    """Flat DEM produces zero positive-terrain difference everywhere."""
    dem = np.full((16, 16), 100.0, dtype=np.float32)
    diff, mask = compute_positive_terrain(dem, threshold=0.5)
    assert np.allclose(diff, 0.0)
    assert not mask.any()


def test_pt_lights_up_crater_rim() -> None:
    """The Gaussian-rim ring is locally convex -> positive PT."""
    dem = make_crater_dem(
        shape=(96, 96),
        craters=[SyntheticCrater(cx=48, cy=48, diameter=40, depth=300, rim_height=80)],
    )
    diff, mask = compute_positive_terrain(dem, threshold=2.0)
    # The rim ring should produce significantly positive PT values.
    rim = diff[48, 48 + 20]
    assert float(rim) > 2.0
    # And the bowl interior should be negative (concave).
    bowl = diff[48, 48]
    assert float(bowl) < 0.0
    # Mask captures rim ring but not bowl center.
    assert bool(mask[48, 48 + 20])
    assert not bool(mask[48, 48])


def test_pt_sign_convention_locked() -> None:
    """A bump (locally higher than surroundings) is positive, never negative."""
    dem = np.zeros((11, 11), dtype=np.float32)
    dem[5, 5] = 100.0
    diff, _ = compute_positive_terrain(dem, threshold=0.0)
    # The bump should be positive at its peak and along its 8-neighbour ring.
    assert float(diff[5, 5]) > 0.0
