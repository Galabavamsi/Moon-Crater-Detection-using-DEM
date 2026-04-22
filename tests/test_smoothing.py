from __future__ import annotations

import numpy as np
import pytest

from lunar_craters.preprocess.smoothing import mean_smooth


def test_smoothing_constant_is_constant() -> None:
    """Mean filter over a constant raster is a no-op."""
    dem = np.full((16, 16), 7.0, dtype=np.float32)
    out = mean_smooth(dem, window=3)
    assert np.allclose(out, 7.0)


def test_smoothing_window_one_is_identity() -> None:
    """A 1x1 window is the identity smoother."""
    rng = np.random.default_rng(0)
    dem = rng.standard_normal((20, 20)).astype(np.float32)
    out = mean_smooth(dem, window=1)
    assert np.allclose(out, dem)


def test_smoothing_attenuates_a_spike() -> None:
    """A single-pixel spike loses ~8/9 of its amplitude under a 3x3 mean."""
    dem = np.zeros((11, 11), dtype=np.float32)
    dem[5, 5] = 9.0
    out = mean_smooth(dem, window=3)
    # Reflect padding leaves the spike's center mass = 9/9 = 1.0
    assert float(out[5, 5]) == pytest.approx(1.0, abs=1e-5)
    # And the immediate neighbour also gets 1/9 of the mass
    assert float(out[5, 6]) == pytest.approx(1.0, abs=1e-5)


def test_smoothing_rejects_even_window() -> None:
    with pytest.raises(ValueError):
        mean_smooth(np.zeros((4, 4), dtype=np.float32), window=2)
