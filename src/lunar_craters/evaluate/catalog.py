"""Catalog loader: reference (LU60645 / Robbins / Head) and detected (ours).

The pipeline is **catalog-agnostic** — every reader produces the same
canonical schema:

    crater_id (int), center_lon (deg, 0..360 east-positive), center_lat (deg),
    diameter_km (float), source (str)

This means evaluation works against any reference catalog (LU60645GT,
Robbins 2019, Head et al. 2010, hand-crafted, ...) without code changes.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np


@dataclass
class CraterRecord:
    """Canonical crater record used by the evaluator."""
    crater_id: int
    center_lon: float    # 0..360 deg east
    center_lat: float    # -90..90 deg
    diameter_km: float
    source: str = ""

    @property
    def radius_km(self) -> float:
        return 0.5 * self.diameter_km


def _normalise_lon(lon: float) -> float:
    """Map any longitude convention to ``[0, 360)`` east-positive."""
    return float(lon) % 360.0


def load_generic_csv(
    path: Path,
    *,
    lon_col: str = "center_lon",
    lat_col: str = "center_lat",
    diameter_col: str = "diameter_km",
    source: str = "",
) -> list[CraterRecord]:
    """Load a CSV with explicit column names. Use this for our own outputs."""
    out: list[CraterRecord] = []
    with path.open() as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader):
            try:
                lon = _normalise_lon(float(row[lon_col]))
                lat = float(row[lat_col])
                diam = float(row[diameter_col])
            except (KeyError, ValueError):
                continue
            out.append(CraterRecord(
                crater_id=int(row.get("crater_id", i)),
                center_lon=lon, center_lat=lat,
                diameter_km=diam, source=source or path.stem,
            ))
    return out


def load_robbins_2018(path: Path) -> list[CraterRecord]:
    """Load the Robbins (2018/2019) 1.3M lunar crater CSV.

    Robbins' file column conventions (from the database documentation):

    * ``LON_CIRC_IMG``     (degrees east, 0..360, planetocentric)
    * ``LAT_CIRC_IMG``     (degrees, -90..90)
    * ``DIAM_CIRC_IMG``    (km)

    There are also ``_ELLI_`` (ellipse fits) variants — we keep the circle-
    fit columns to stay homogeneous with our own pipeline.
    """
    out: list[CraterRecord] = []
    with path.open() as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader):
            lon_raw = row.get("LON_CIRC_IMG") or row.get("LON_ELLI_IMG")
            lat_raw = row.get("LAT_CIRC_IMG") or row.get("LAT_ELLI_IMG")
            diam_raw = row.get("DIAM_CIRC_IMG") or row.get("DIAM_ELLI_MAJOR_IMG")
            if lon_raw is None or lat_raw is None or diam_raw is None:
                continue
            try:
                lon = _normalise_lon(float(lon_raw))
                lat = float(lat_raw)
                diam = float(diam_raw)
            except ValueError:
                continue
            out.append(CraterRecord(
                crater_id=int(row.get("CRATER_ID", i)) if str(row.get("CRATER_ID", "")).isdigit() else i,
                center_lon=lon, center_lat=lat,
                diameter_km=diam, source="robbins_2018",
            ))
    return out


def load_lu60645(path: Path) -> list[CraterRecord]:
    """Load the LU60645GT catalog (Salamuniccar et al. 2012).

    LU60645GT files have evolved over the years; the most common variants
    have either named-column CSVs or whitespace-separated rows with
    ``[id lon lat diameter ...]``.  We try the named-column path first
    (column names: ``LON``, ``LAT``, ``D`` or ``DIAM`` in km), and fall
    back to a positional ``id, lon, lat, diam_km`` parse.
    """
    out: list[CraterRecord] = []
    text = path.read_text()
    first_line = text.splitlines()[0].lower() if text else ""
    is_csv_with_header = "," in first_line and ("lon" in first_line or "lat" in first_line)

    if is_csv_with_header:
        with path.open() as f:
            reader = csv.DictReader(f)
            for i, row in enumerate(reader):
                lon_raw = row.get("LON") or row.get("Lon") or row.get("lon")
                lat_raw = row.get("LAT") or row.get("Lat") or row.get("lat")
                diam_raw = row.get("D") or row.get("DIAM") or row.get("Diam") or row.get("diam_km")
                if lon_raw is None or lat_raw is None or diam_raw is None:
                    continue
                try:
                    out.append(CraterRecord(
                        crater_id=i, center_lon=_normalise_lon(float(lon_raw)),
                        center_lat=float(lat_raw), diameter_km=float(diam_raw),
                        source="lu60645",
                    ))
                except ValueError:
                    continue
        return out

    # Fall back to whitespace-separated, positional layout.
    for i, line in enumerate(text.splitlines()):
        parts = line.split()
        if len(parts) < 4:
            continue
        try:
            lon = _normalise_lon(float(parts[1]))
            lat = float(parts[2])
            diam = float(parts[3])
        except ValueError:
            continue
        out.append(CraterRecord(
            crater_id=i, center_lon=lon, center_lat=lat,
            diameter_km=diam, source="lu60645",
        ))
    return out


def filter_to_roi(
    records: Iterable[CraterRecord],
    *,
    lon_min: float, lon_max: float,
    lat_min: float, lat_max: float,
    min_diameter_km: float = 0.0,
    max_diameter_km: float = float("inf"),
) -> list[CraterRecord]:
    """Restrict a record list to the ROI bounds and a diameter window.

    ``lon_min`` / ``lon_max`` follow the same 0..360 east-positive
    convention as the records.  Records that straddle the ROI boundary
    purely by their *centre* count as in-ROI; partial overlap of the rim
    is intentionally not considered (matches the paper's evaluation, which
    is centre-based)."""
    out = []
    for r in records:
        if r.diameter_km < min_diameter_km or r.diameter_km > max_diameter_km:
            continue
        if not (lat_min <= r.center_lat <= lat_max):
            continue
        if not (lon_min <= r.center_lon <= lon_max):
            continue
        out.append(r)
    return out


def records_to_arrays(records: list[CraterRecord]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return ``(lon[N], lat[N], diam_km[N])`` numpy arrays."""
    if not records:
        return np.empty(0), np.empty(0), np.empty(0)
    lon = np.array([r.center_lon for r in records], dtype=np.float64)
    lat = np.array([r.center_lat for r in records], dtype=np.float64)
    diam = np.array([r.diameter_km for r in records], dtype=np.float64)
    return lon, lat, diam
