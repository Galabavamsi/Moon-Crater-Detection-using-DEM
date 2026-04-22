"""End-to-end Phase-3 integration test on a synthetic crater DEM.

We synthesise a DEM with three Gaussian-bowl craters of known centre /
diameter, run the full pipeline (preprocess -> morphology -> components ->
circle fit), and assert that each known crater is recovered with the
correct centre and a diameter close to the true value.
"""
from __future__ import annotations

import numpy as np
import pytest

from lunar_craters.detect import (
    ExtractionConfig,
    extract_craters,
    iter_components,
    label_components,
    run_morphology,
)
from lunar_craters.preprocess import compute_positive_terrain, compute_soa_pair
from tests.fixtures.synthetic import SyntheticCrater, make_crater_dem


@pytest.fixture
def synthetic_dem_three_craters():
    craters = [
        SyntheticCrater(cx=80, cy=80, diameter=40, depth=400, rim_height=120),
        SyntheticCrater(cx=200, cy=120, diameter=60, depth=600, rim_height=200),
        SyntheticCrater(cx=140, cy=220, diameter=24, depth=200, rim_height=80),
    ]
    dem = make_crater_dem(shape=(300, 300), craters=craters, base_elevation=0.0)
    return dem, craters


def test_pipeline_recovers_synthetic_craters(synthetic_dem_three_craters) -> None:
    dem, true_craters = synthetic_dem_three_craters

    # ----- preprocess (paper §2.1 + §2.2 in test units) --------------------
    g = 1.0   # synthetic grid spacing in "metres" (we keep it 1 for clarity)
    _, _, _, soa_corr = compute_soa_pair(dem, gx=g, gy=g)
    pt_diff, _ = compute_positive_terrain(dem, threshold=None)

    # Threshold using the empirical 80th percentile - the synthetic data
    # is well-separated so 80 / 60 is plenty.
    soa_mask = soa_corr >= np.percentile(soa_corr, 80)
    pt_mask = pt_diff >= np.percentile(pt_diff, 60)
    sp_mask = soa_mask & pt_mask

    # ----- morphology -------------------------------------------------------
    stages = run_morphology(sp_mask, spur_iters=20, min_area=8)
    skeleton = stages["opened"]
    assert int(skeleton.sum()) > 0, "morphology eradicated all foreground"

    # ----- connected components + circle fitting ---------------------------
    labels, n = label_components(skeleton)
    cfg = ExtractionConfig(
        min_diameter_km=0.005,        # tiny because our test "metres" are unit-px
        max_diameter_km=1.0,
        min_arc_pixels=8,
        min_completeness=0.20,
        fit_residual_max=0.50,
        fit_method="taubin",
    )

    def _id_xy(row, col):
        # Identity transform: this synthetic DEM has no real CRS.
        return float(col), float(row)

    craters = extract_craters(
        iter_components(labels, n, min_pixels=cfg.min_arc_pixels),
        config=cfg,
        pixel_to_lonlat=_id_xy,
        meters_per_pixel=(1.0, 1.0),  # 1 m per pixel
    )

    assert len(craters) >= len(true_craters), (
        f"expected to recover all {len(true_craters)} craters, got {len(craters)}"
    )

    # ----- match each true crater to nearest detection ---------------------
    for t in true_craters:
        closest = min(craters, key=lambda c: (c.pixel_cx - t.cx) ** 2 + (c.pixel_cy - t.cy) ** 2)
        assert abs(closest.pixel_cx - t.cx) <= 4.0, f"cx off for crater at {t.cx},{t.cy}"
        assert abs(closest.pixel_cy - t.cy) <= 4.0, f"cy off for crater at {t.cx},{t.cy}"
        # Diameter within +/- 30% of truth.
        assert 0.7 * t.diameter <= closest.diameter_px <= 1.3 * t.diameter, (
            f"diameter off: got {closest.diameter_px:.1f}, want ~{t.diameter}"
        )
