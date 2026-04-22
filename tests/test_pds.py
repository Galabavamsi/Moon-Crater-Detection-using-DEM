"""Tests for the PDS3 label parser and IMG reader."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from lunar_craters.io.pds import parse_pds_label, read_pds

REPO_ROOT = Path(__file__).resolve().parents[1]
TILE_LBL = REPO_ROOT / "data/raw/dem/SLDEM2015_256_0N_60N_000_120_FLOAT.LBL"
TILE_IMG = REPO_ROOT / "data/raw/dem/SLDEM2015_256_0N_60N_000_120_FLOAT.IMG"


def test_parse_label_smoke() -> None:
    """Basic parser sanity check on a compact synthetic PDS3 label."""
    text = """
    PDS_VERSION_ID            = "PDS3"
    PRODUCT_ID                = "FOO"
    /* a comment */
    OBJECT                    = IMAGE
      LINES                   = 10
      LINE_SAMPLES            = 20
      SAMPLE_TYPE             = PC_REAL
      SAMPLE_BITS             = 32
      UNIT                    = KILOMETER
    END_OBJECT                = IMAGE

    OBJECT                    = IMAGE_MAP_PROJECTION
      MAP_RESOLUTION          = 256 <pix/deg>
      A_AXIS_RADIUS           = 1737.4 <km>
      WESTERNMOST_LONGITUDE   = 0 <deg>
      EASTERNMOST_LONGITUDE   = 120 <deg>
      MINIMUM_LATITUDE        = 0 <deg>
      MAXIMUM_LATITUDE        = 60 <deg>
      CENTER_LATITUDE         = 0 <deg>
      CENTER_LONGITUDE        = 180 <deg>
      LINE_PROJECTION_OFFSET  = 15359.5 <pix>
      SAMPLE_PROJECTION_OFFSET= 46079.5 <pix>
    END_OBJECT                = IMAGE_MAP_PROJECTION
    END
    """
    lbl = parse_pds_label(text)
    assert lbl["PDS_VERSION_ID"] == "PDS3"
    assert lbl["PRODUCT_ID"] == "FOO"
    img = lbl["IMAGE"]
    assert img["LINES"] == 10
    assert img["LINE_SAMPLES"] == 20
    assert img["SAMPLE_TYPE"] == "PC_REAL"
    assert img["UNIT"] == "KILOMETER"
    proj = lbl["IMAGE_MAP_PROJECTION"]
    assert proj["MAP_RESOLUTION"] == 256
    assert proj["A_AXIS_RADIUS"] == pytest.approx(1737.4)
    assert proj["WESTERNMOST_LONGITUDE"] == 0


def test_parse_label_multiline_string_and_list() -> None:
    """Quoted strings and lists that span multiple lines must survive intact."""
    text = """
    DESCRIPTION = "This is a long
       multi-line
       description."
    MISSION_PHASE_NAME = {"COMMISSIONING", "NOMINAL",
                          "EXTENDED"}
    END
    """
    lbl = parse_pds_label(text)
    assert "multi-line" in lbl["DESCRIPTION"]
    assert lbl["MISSION_PHASE_NAME"] == ["COMMISSIONING", "NOMINAL", "EXTENDED"]


@pytest.mark.skipif(not TILE_LBL.exists(), reason="SLDEM2015 tile not downloaded")
def test_parse_real_sldem_label() -> None:
    """Parse the actual tile label and cross-check key fields."""
    lbl = parse_pds_label(TILE_LBL.read_text())
    img = lbl["UNCOMPRESSED_FILE"]["IMAGE"]
    assert img["LINES"] == 15360
    assert img["LINE_SAMPLES"] == 30720
    assert img["SAMPLE_TYPE"] == "PC_REAL"
    assert img["SAMPLE_BITS"] == 32
    assert img["UNIT"] == "KILOMETER"
    proj = lbl["IMAGE_MAP_PROJECTION"]
    assert proj["MAP_RESOLUTION"] == 256
    assert proj["A_AXIS_RADIUS"] == pytest.approx(1737.4)


@pytest.mark.skipif(not TILE_IMG.exists(), reason="SLDEM2015 tile not downloaded")
def test_read_real_tile_window() -> None:
    """Read a small corner window of the tile; verify unit + dtype + sanity."""
    img = read_pds(TILE_IMG, row_slice=slice(0, 32), col_slice=slice(0, 32))
    assert img.array.shape == (32, 32)
    assert img.array.dtype == np.float32
    assert img.unit == "meter"
    # Values on the Moon are ~+/- 10 km relative to the reference sphere;
    # after km->m conversion they should live in tens of thousands of metres.
    assert float(np.abs(img.array).max()) < 20_000.0
    assert img.geotransform.n_lines == 15360
    assert img.geotransform.n_samples == 30720
    assert img.geotransform.map_resolution == 256
    assert img.body_radius_km == pytest.approx(1737.4)
