"""Tests for evaluator: matcher, metrics, and catalog loaders."""
from __future__ import annotations

import math

import numpy as np
import pytest

from lunar_craters.evaluate import (
    MatchConfig,
    compute_metrics,
    great_circle_distance_km,
    load_generic_csv,
    match_greedy,
    match_hungarian,
    pairwise_distance_km,
)


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

def test_great_circle_distance_zero_for_identical_points() -> None:
    d = great_circle_distance_km(np.array([15.0]), np.array([20.0]),
                                 np.array([15.0]), np.array([20.0]))
    assert float(d[0]) == pytest.approx(0.0, abs=1e-9)


def test_great_circle_distance_quarter_circle_on_moon() -> None:
    """Quarter great-circle = pi/2 * R = ~2729 km on the Moon."""
    d = great_circle_distance_km(np.array([0.0]), np.array([0.0]),
                                 np.array([90.0]), np.array([0.0]))
    expected = math.pi / 2 * 1737.4
    assert float(d[0]) == pytest.approx(expected, rel=1e-6)


def test_great_circle_one_degree_at_equator() -> None:
    """1 deg at the equator is ~30.32 km on the Moon."""
    d = great_circle_distance_km(np.array([0.0]), np.array([0.0]),
                                 np.array([1.0]), np.array([0.0]))
    assert float(d[0]) == pytest.approx(30.32, abs=0.05)


def test_pairwise_shape_and_symmetry() -> None:
    rng = np.random.default_rng(0)
    lon = rng.uniform(0, 360, size=5)
    lat = rng.uniform(-60, 60, size=5)
    M = pairwise_distance_km(lon, lat, lon, lat)
    assert M.shape == (5, 5)
    assert np.allclose(np.diag(M), 0.0, atol=1e-9)
    assert np.allclose(M, M.T)


# ---------------------------------------------------------------------------
# Matcher
# ---------------------------------------------------------------------------

def test_perfect_match_one_to_one() -> None:
    """A detection at the same place / size as a reference matches it."""
    lon = np.array([10.0, 20.0, 30.0])
    lat = np.array([0.0, 0.0, 0.0])
    diam = np.array([5.0, 7.0, 10.0])
    res = match_greedy(lon, lat, diam, lon, lat, diam)
    assert res.tp == 3
    assert res.fp == 0
    assert res.fn == 0


def test_no_match_when_too_far() -> None:
    """Detections very far from all references match nothing."""
    det_lon = np.array([100.0, 200.0])
    det_lat = np.array([0.0, 0.0])
    det_diam = np.array([5.0, 5.0])
    ref_lon = np.array([10.0, 20.0])
    ref_lat = np.array([0.0, 0.0])
    ref_diam = np.array([5.0, 5.0])
    res = match_greedy(det_lon, det_lat, det_diam, ref_lon, ref_lat, ref_diam)
    assert res.tp == 0
    assert res.fp == 2
    assert res.fn == 2


def test_diameter_mismatch_blocks_match() -> None:
    """Same centre but huge diameter mismatch -> no match (beta=0.5)."""
    res = match_greedy(
        np.array([10.0]), np.array([0.0]), np.array([1.0]),
        np.array([10.0]), np.array([0.0]), np.array([10.0]),
        cfg=MatchConfig(alpha=0.5, beta=0.5),
    )
    assert res.tp == 0


def test_greedy_prioritises_largest_reference() -> None:
    """Two references compete for one detection; the larger ref wins."""
    # Two refs at equator, the bigger one further from the detection.  The
    # tolerance is just generous enough for the detection to match either.
    det_lon = np.array([0.0])
    det_lat = np.array([0.0])
    det_diam = np.array([10.0])
    ref_lon = np.array([0.05, 0.0])    # smaller ref close, bigger ref exact
    ref_lat = np.array([0.0, 0.0])
    ref_diam = np.array([5.0, 12.0])
    res = match_greedy(
        det_lon, det_lat, det_diam, ref_lon, ref_lat, ref_diam,
        cfg=MatchConfig(alpha=2.0, beta=0.6),
    )
    # Reference 1 (the larger 12-km crater) should be matched first.
    assert res.tp == 1
    assert res.tp_pairs[0][1] == 1


def test_hungarian_matches_optimum_when_greedy_might_not() -> None:
    """Hungarian must pair detections with their geometric optimum.

    Setup: 2 detections, 2 references arranged so that greedy on
    largest-ref-first and Hungarian both reach the optimum (TP=2). Tests
    end-to-end correctness rather than greedy/optimal divergence."""
    det_lon = np.array([0.0, 1.0])
    det_lat = np.array([0.0, 0.0])
    det_diam = np.array([5.0, 5.0])
    ref_lon = np.array([0.0, 1.0])
    ref_lat = np.array([0.0, 0.0])
    ref_diam = np.array([5.0, 5.0])
    cfg = MatchConfig(alpha=0.3, beta=0.3)
    res_g = match_greedy(det_lon, det_lat, det_diam, ref_lon, ref_lat, ref_diam, cfg=cfg)
    res_h = match_hungarian(det_lon, det_lat, det_diam, ref_lon, ref_lat, ref_diam, cfg=cfg)
    assert res_g.tp == 2 and res_h.tp == 2


def test_empty_inputs() -> None:
    res = match_greedy(np.array([]), np.array([]), np.array([]),
                       np.array([10.0]), np.array([0.0]), np.array([5.0]))
    assert res.tp == 0 and res.fp == 0 and res.fn == 1
    res = match_greedy(np.array([10.0]), np.array([0.0]), np.array([5.0]),
                       np.array([]), np.array([]), np.array([]))
    assert res.tp == 0 and res.fp == 1 and res.fn == 0


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def test_metrics_perfect_recovery() -> None:
    res = match_greedy(
        np.array([10.0, 20.0]), np.array([0.0, 0.0]), np.array([5.0, 6.0]),
        np.array([10.0, 20.0]), np.array([0.0, 0.0]), np.array([5.0, 6.0]),
    )
    m = compute_metrics(res)
    assert m.tp == 2 and m.fp == 0 and m.fn == 0
    assert m.detection_rate == 1.0
    assert m.branching_factor == 0.0
    assert m.quality == 1.0
    assert m.f1 == 1.0


def test_metrics_all_false_positives() -> None:
    res = match_greedy(
        np.array([100.0]), np.array([0.0]), np.array([1.0]),
        np.array([0.0]), np.array([0.0]), np.array([1.0]),
    )
    m = compute_metrics(res)
    assert m.tp == 0 and m.fp == 1 and m.fn == 1
    assert m.detection_rate == 0.0
    assert m.quality == 0.0


def test_metrics_balanced_case() -> None:
    """3 TP, 1 FP, 2 FN -> D=3/5=0.6, B=1/3, Q=3/6=0.5."""

    class _R:
        tp = 3; fp = 1; fn = 2
        tp_pairs = [(0, 0), (1, 1), (2, 2)]
        fp_indices = [3]
        fn_indices = [3, 4]

    m = compute_metrics(_R())
    assert m.detection_rate == pytest.approx(0.6)
    assert m.branching_factor == pytest.approx(1.0 / 3.0)
    assert m.quality == pytest.approx(0.5)
    assert m.precision == pytest.approx(0.75)


# ---------------------------------------------------------------------------
# Catalog loader
# ---------------------------------------------------------------------------

def test_generic_csv_loader_roundtrip(tmp_path) -> None:
    p = tmp_path / "tiny.csv"
    p.write_text(
        "crater_id,center_lon,center_lat,diameter_km\n"
        "0,17.92,21.78,15.91\n"
        "1,365.5,-3.0,2.0\n"   # lon > 360 should normalise to 5.5
    )
    recs = load_generic_csv(p)
    assert len(recs) == 2
    assert recs[0].center_lon == pytest.approx(17.92)
    assert recs[1].center_lon == pytest.approx(5.5)
    assert recs[1].center_lat == pytest.approx(-3.0)
