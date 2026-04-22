"""Tests for :mod:`lunar_craters.utils.geotransform`."""
from __future__ import annotations

import math

import numpy as np
import pytest

from lunar_craters.utils.geotransform import Geotransform


@pytest.fixture
def sldem_tile_gt() -> Geotransform:
    """Geotransform matching SLDEM2015_256_0N_60N_000_120 (from the real label)."""
    return Geotransform(
        map_resolution=256.0,
        line_proj_offset=15359.5,
        sample_proj_offset=46079.5,
        center_lat=0.0,
        center_lon=180.0,
        body_radius_km=1737.4,
        westernmost_longitude=0.0,
        easternmost_longitude=120.0,
        northernmost_latitude=60.0,
        southernmost_latitude=0.0,
        n_lines=15360,
        n_samples=30720,
    )


def test_corners(sldem_tile_gt: Geotransform) -> None:
    """Pixel (0,0) is the NW corner (≈0°E, 60°N); (last,last) is SE (~120°E, 0°N)."""
    lon_nw, lat_nw = sldem_tile_gt.lonlat_of_pixel(0, 0)
    lon_se, lat_se = sldem_tile_gt.lonlat_of_pixel(15359, 30719)
    assert float(lat_nw) == pytest.approx(60.0, abs=1e-2)
    assert float(lat_se) == pytest.approx(0.0, abs=1e-2)
    assert float(lon_nw) == pytest.approx(0.0, abs=1e-2)
    assert float(lon_se) == pytest.approx(120.0, abs=1e-2)


def test_roundtrip(sldem_tile_gt: Geotransform) -> None:
    rows = np.array([0, 100, 1000, 15000], dtype=float)
    cols = np.array([0, 200, 5000, 30000], dtype=float)
    lons, lats = sldem_tile_gt.lonlat_of_pixel(rows, cols)
    rows2, cols2 = sldem_tile_gt.pixel_of_lonlat(lons, lats)
    assert np.allclose(rows, rows2, atol=1e-6)
    assert np.allclose(cols, cols2, atol=1e-6)


def test_mpp_equator_matches_map_scale(sldem_tile_gt: Geotransform) -> None:
    """At 0° latitude, m/pixel must equal 2*pi*R/(ppd*360) to machine precision."""
    m_lat, m_lon = sldem_tile_gt.meters_per_pixel(0.0)
    expected = 2 * math.pi * 1737.4 * 1000.0 / (256.0 * 360.0)
    assert float(m_lat) == pytest.approx(expected, rel=1e-6)
    assert float(m_lon) == pytest.approx(expected, rel=1e-6)
    # Real label records MAP_SCALE = 0.1184505876 km/pix.
    assert float(m_lat) == pytest.approx(118.4505876, rel=1e-5)


def test_mpp_varies_with_latitude(sldem_tile_gt: Geotransform) -> None:
    """m/pixel north-south is constant; east-west shrinks as cos(lat)."""
    m_lat_0, m_lon_0 = sldem_tile_gt.meters_per_pixel(0.0)
    m_lat_60, m_lon_60 = sldem_tile_gt.meters_per_pixel(60.0)
    assert float(m_lat_0) == pytest.approx(float(m_lat_60), rel=1e-9)
    assert float(m_lon_60) == pytest.approx(float(m_lon_0) * 0.5, rel=1e-6)


def test_window_for_mare_serenitatis(sldem_tile_gt: Geotransform) -> None:
    """The configured Mare Serenitatis bbox must fall inside this tile."""
    rs, cs = sldem_tile_gt.window_for_bbox(11.26, 28.04, 19.32, 34.63)
    n_rows = rs.stop - rs.start
    n_cols = cs.stop - cs.start
    # Expected ~256 * (34.63 - 19.32) rows = ~3919 and ~4296 cols.
    assert 3917 <= n_rows <= 3922
    assert 4294 <= n_cols <= 4298
    # Window must be strictly inside the tile.
    assert 0 <= rs.start < rs.stop <= 15360
    assert 0 <= cs.start < cs.stop <= 30720


def test_window_rejects_out_of_bounds(sldem_tile_gt: Geotransform) -> None:
    """A bbox outside the tile must raise ValueError, not silently clip."""
    with pytest.raises(ValueError):
        sldem_tile_gt.window_for_bbox(121.0, 130.0, 10.0, 20.0)  # lon past east edge
    with pytest.raises(ValueError):
        sldem_tile_gt.window_for_bbox(10.0, 20.0, -5.0, 5.0)     # lat past south edge
