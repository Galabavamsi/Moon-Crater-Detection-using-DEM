"""Geotransform for SLDEM2015 simple-cylindrical PDS3 tiles.

Implements the PDS3 IMAGE_MAP_PROJECTION conventions for *simple cylindrical*
(equirectangular) projections on a spherical body:

    lon(sample) = center_lon + (sample - sample_proj_offset) / map_resolution
    lat(line)   = center_lat - (line   - line_proj_offset  ) / map_resolution

and their inverses. `map_resolution` is in *pixels per degree*, matching the
SLDEM2015 products.

Latitude-dependent pixel size (for SOA's `g`, for example) is computed with
the body radius read from the label (A_AXIS_RADIUS).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Tuple

import numpy as np


@dataclass(frozen=True)
class Geotransform:
    """Pixel <-> (lon, lat) mapping for a simple-cylindrical tile."""

    map_resolution: float            # pixels per degree
    line_proj_offset: float          # line coord of CENTER_LATITUDE
    sample_proj_offset: float        # sample coord of CENTER_LONGITUDE
    center_lat: float                # deg
    center_lon: float                # deg
    body_radius_km: float            # e.g. 1737.4 for the Moon
    westernmost_longitude: float     # deg
    easternmost_longitude: float     # deg
    northernmost_latitude: float     # deg
    southernmost_latitude: float     # deg
    positive_longitude_direction: str = "EAST"
    n_lines: int = 0
    n_samples: int = 0

    # ---------------- forward/inverse mapping ----------------

    def lat_of_row(self, row: float | np.ndarray) -> np.ndarray:
        row_a = np.asarray(row, dtype=float)
        return self.center_lat - (row_a - self.line_proj_offset) / self.map_resolution

    def lon_of_col(self, col: float | np.ndarray) -> np.ndarray:
        col_a = np.asarray(col, dtype=float)
        return self.center_lon + (col_a - self.sample_proj_offset) / self.map_resolution

    def lonlat_of_pixel(
        self, row: float | np.ndarray, col: float | np.ndarray
    ) -> Tuple[np.ndarray, np.ndarray]:
        return self.lon_of_col(col), self.lat_of_row(row)

    def pixel_of_lonlat(
        self, lon: float | np.ndarray, lat: float | np.ndarray
    ) -> Tuple[np.ndarray, np.ndarray]:
        lon_a = np.asarray(lon, dtype=float)
        lat_a = np.asarray(lat, dtype=float)
        sample = self.sample_proj_offset + (lon_a - self.center_lon) * self.map_resolution
        line = self.line_proj_offset - (lat_a - self.center_lat) * self.map_resolution
        return line, sample

    # ---------------- metric helpers ----------------

    def meters_per_pixel(
        self, latitude_deg: float | np.ndarray
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Return ``(m_per_pix_lat, m_per_pix_lon)`` at the given latitude(s).

        For a simple-cylindrical raster on a sphere of radius R:

            dphi (rad) = pi / (180 * map_resolution)
            m/pix lat  = R * dphi                 (constant in latitude)
            m/pix lon  = R * cos(lat) * dphi      (shrinks toward the poles)
        """
        d_phi = math.pi / (180.0 * self.map_resolution)
        r_m = self.body_radius_km * 1000.0
        lat_rad = np.deg2rad(np.asarray(latitude_deg, dtype=float))
        m_lat = np.full_like(lat_rad, r_m * d_phi, dtype=float)
        m_lon = r_m * np.cos(lat_rad) * d_phi
        return m_lat, m_lon

    def window_for_bbox(
        self,
        lon_min: float,
        lon_max: float,
        lat_min: float,
        lat_max: float,
    ) -> Tuple[slice, slice]:
        """Smallest (row, col) slice covering the lon/lat bbox.

        Raises ``ValueError`` if the bbox falls outside the tile.  The
        returned slices use half-open Python semantics (``stop`` exclusive).
        """
        r_top, c_left = self.pixel_of_lonlat(lon_min, lat_max)
        r_bot, c_right = self.pixel_of_lonlat(lon_max, lat_min)
        rows = (float(r_top), float(r_bot))
        cols = (float(c_left), float(c_right))

        row_0 = int(math.floor(min(rows)))
        row_1 = int(math.ceil(max(rows))) + 1
        col_0 = int(math.floor(min(cols)))
        col_1 = int(math.ceil(max(cols))) + 1

        if (
            row_0 < 0
            or col_0 < 0
            or row_1 > self.n_lines
            or col_1 > self.n_samples
            or row_0 >= row_1
            or col_0 >= col_1
        ):
            raise ValueError(
                f"BBox lon=[{lon_min},{lon_max}] lat=[{lat_min},{lat_max}] "
                f"outside tile (got rows[{row_0},{row_1}), cols[{col_0},{col_1}), "
                f"tile is {self.n_lines}x{self.n_samples})."
            )
        return slice(row_0, row_1), slice(col_0, col_1)
