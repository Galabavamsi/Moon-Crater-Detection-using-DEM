from __future__ import annotations

import numpy as np
import pytest

from lunar_craters.preprocess.aspect import (
    NODATA_ASPECT,
    compute_aspect,
    grid_spacing_for_roi,
)
from tests.fixtures.synthetic import SyntheticCrater, make_crater_dem


def test_aspect_shape_and_border() -> None:
    """Output shape matches input; the 1-pixel border is the NODATA sentinel."""
    dem = make_crater_dem(shape=(32, 32))
    aspect = compute_aspect(dem, gx=1.0, gy=1.0)
    assert aspect.shape == dem.shape
    # Borders are nodata
    assert np.all(aspect[0, :] == NODATA_ASPECT)
    assert np.all(aspect[-1, :] == NODATA_ASPECT)
    assert np.all(aspect[:, 0] == NODATA_ASPECT)
    assert np.all(aspect[:, -1] == NODATA_ASPECT)


def test_aspect_flat_dem_is_nodata() -> None:
    """A perfectly flat DEM has zero gradient everywhere -> all NODATA."""
    dem = np.full((16, 16), 100.0, dtype=np.float32)
    aspect = compute_aspect(dem, gx=1.0, gy=1.0)
    assert np.all(aspect == NODATA_ASPECT)


def test_aspect_uniform_east_facing_slope() -> None:
    """A plane that drops to the east has aspect ~ 90 (east-facing)."""
    rows, cols = 16, 16
    # z(x) decreasing east -> west-high, east-low. The slope faces *east*.
    x = np.arange(cols, dtype=np.float32)
    dem = np.tile(-x, (rows, 1))  # drops one unit per east step
    aspect = compute_aspect(dem, gx=1.0, gy=1.0)
    interior = aspect[1:-1, 1:-1]
    assert np.all(interior >= 0)
    assert float(np.mean(interior)) == pytest.approx(90.0, abs=1.0)


def test_aspect_uniform_south_facing_slope() -> None:
    """Row 0 = north (high), increasing row = south (low) -> aspect ~ 180."""
    rows, cols = 16, 16
    y = np.arange(rows, dtype=np.float32).reshape(-1, 1)
    dem = np.tile(-y, (1, cols))  # decreases as we go south
    aspect = compute_aspect(dem, gx=1.0, gy=1.0)
    interior = aspect[1:-1, 1:-1]
    assert float(np.mean(interior)) == pytest.approx(180.0, abs=1.0)


def test_aspect_crater_radial_pattern() -> None:
    """A bowl-shaped crater (no rim) has aspect that points *toward* the center.

    On the east interior wall, terrain rises eastward toward baseline, so the
    *steepest descent* is westward -> aspect ~ 270. The pattern is the
    radial-inward direction at every interior cell.
    """
    dem = make_crater_dem(
        shape=(64, 64),
        craters=[SyntheticCrater(cx=32, cy=32, diameter=20, depth=200, rim_height=0)],
    )
    aspect = compute_aspect(dem, gx=1.0, gy=1.0)
    east_of_center = aspect[32, 40]   # interior wall east of center -> faces W (270)
    west_of_center = aspect[32, 24]   # interior wall west of center -> faces E (90)
    north_of_center = aspect[24, 32]  # interior wall north of center -> faces S (180)
    south_of_center = aspect[40, 32]  # interior wall south of center -> faces N (0/360)
    assert 240 <= east_of_center <= 300
    assert 60  <= west_of_center <= 120
    assert 150 <= north_of_center <= 210
    assert south_of_center <= 30 or south_of_center >= 330


def test_grid_spacing_matches_label_scale() -> None:
    """At 256 ppd on the Moon, spacing matches the label's MAP_SCALE."""
    gx, gy = grid_spacing_for_roi(body_radius_km=1737.4, map_resolution_ppd=256, center_latitude_deg=0.0)
    # Expect ~ 118.45 m at the equator.
    assert gx == pytest.approx(118.4505876, rel=1e-5)
    assert gy == pytest.approx(118.4505876, rel=1e-5)
    # At 60 deg N, gx should halve (cos(60)=0.5); gy unchanged.
    gx60, gy60 = grid_spacing_for_roi(1737.4, 256, 60.0)
    assert gx60 == pytest.approx(gx * 0.5, rel=1e-5)
    assert gy60 == pytest.approx(gy, rel=1e-9)
