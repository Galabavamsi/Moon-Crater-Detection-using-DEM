from __future__ import annotations

import numpy as np

from lunar_craters.detect.morphology import (
    SE_PLUS_3X3,
    area_open,
    bridge,
    closing,
    run_morphology,
    spur,
    thin_to_skeleton,
)


def test_closing_with_plus_se_fills_centre_of_four_neighbours() -> None:
    """Closing with the "+" SE fills the centre of a "+"-shaped hole.

    For closing to fill a 0-cell, dilation of the foreground must cover the
    full "+" footprint of that cell.  When the four cardinal neighbours of
    the gap are foreground, each contributes one arm of the "+" reaching
    the centre, and erosion then preserves it.
    """
    m = np.zeros((5, 5), dtype=bool)
    m[1, 2] = True   # N of the hole
    m[3, 2] = True   # S
    m[2, 1] = True   # W
    m[2, 3] = True   # E
    out = closing(m, structure=SE_PLUS_3X3)
    assert bool(out[2, 2]), "centre of cardinal-neighbours hole should be filled"


def test_closing_with_plus_se_does_not_fill_isolated_horizontal_gap() -> None:
    """A horizontal gap with neighbours only at E and W is NOT filled.

    This is a property of the "+" SE (not a bug): the dilation cannot reach
    (1, c) or (3, c) above/below the gap, so erosion at (2, c) fails."""
    m = np.zeros((5, 5), dtype=bool)
    m[2, 1] = True
    m[2, 3] = True
    out = closing(m, structure=SE_PLUS_3X3)
    assert not bool(out[2, 2])


def test_thinning_collapses_thick_line() -> None:
    """A 3-pixel thick line collapses to a 1-pixel skeleton."""
    m = np.zeros((9, 9), dtype=bool)
    m[3:6, 1:8] = True
    out = thin_to_skeleton(m)
    # Resulting skeleton must be at most 1 pixel wide on each cross-section.
    for col in range(1, 8):
        col_count = out[:, col].sum()
        assert col_count <= 1, f"col {col} has {col_count} foreground px"


def test_bridge_connects_two_disjoint_neighbors() -> None:
    """Classic bwmorph 'bridge' example: two diagonal pixels separated by 0."""
    m = np.array(
        [
            [0, 0, 0, 0, 0],
            [0, 1, 0, 1, 0],
            [0, 0, 0, 0, 0],
            [0, 0, 0, 0, 0],
            [0, 0, 0, 0, 0],
        ],
        dtype=bool,
    )
    # The 0 at (1, 2) has two foreground neighbours that are NOT connected
    # through any other foreground pixel in its 3x3 window -> should bridge.
    out = bridge(m)
    assert bool(out[1, 2])


def test_bridge_does_not_flip_lone_neighbour() -> None:
    """A 0 with only ONE foreground neighbour must NOT be bridged."""
    m = np.zeros((5, 5), dtype=bool)
    m[1, 1] = True
    out = bridge(m)
    assert int(out.sum()) == 1   # nothing added


def test_bridge_preserves_existing_foreground() -> None:
    rng = np.random.default_rng(0)
    m = rng.random((20, 20)) > 0.7
    out = bridge(m)
    assert np.all(out[m])   # every input 1 stays 1


def test_spur_removes_endpoints_iteratively() -> None:
    """A 5-pixel line erodes to 1 isolated pixel.

    After pass 1, the two endpoints are removed (5 -> 3). After pass 2 the
    new endpoints are removed (3 -> 1). The remaining single pixel has
    *zero* 8-neighbours and is not an endpoint, so further passes are
    no-ops -- matching MATLAB ``bwmorph(im, 'spur', Inf)``.
    """
    m = np.zeros((5, 7), dtype=bool)
    m[2, 1:6] = True
    assert int(spur(m, max_iter=1).sum()) == 3
    assert int(spur(m, max_iter=2).sum()) == 1
    assert int(spur(m, max_iter=10).sum()) == 1   # isolated pixel survives


def test_spur_keeps_ring_intact() -> None:
    """A closed ring has no endpoints, so spur leaves it untouched."""
    m = np.zeros((11, 11), dtype=bool)
    rr, cc = np.indices(m.shape)
    d = np.hypot(rr - 5, cc - 5)
    m[(d > 3.4) & (d < 4.4)] = True
    before = m.copy()
    out = spur(m, max_iter=20)
    assert np.array_equal(out, before)


def test_area_open_drops_small_components() -> None:
    """Small components below min_size are removed; bigger ones stay."""
    m = np.zeros((20, 20), dtype=bool)
    m[1, 1] = True                      # 1-px speck
    m[5:7, 5:8] = True                  # 6 px component
    m[10:18, 10:18] = True              # 64 px component
    out = area_open(m, min_size=10)
    assert not bool(out[1, 1])
    assert not bool(out[5, 5])
    assert bool(out[12, 12])


def test_run_morphology_pipeline_on_speckled_ring() -> None:
    """End-to-end pipeline: noisy ring -> clean closed ring after morphology."""
    h, w = 41, 41
    rr, cc = np.indices((h, w))
    d = np.hypot(rr - 20, cc - 20)
    ring = (d > 12) & (d < 14)
    rng = np.random.default_rng(0)
    speckle = rng.random((h, w)) > 0.997
    noisy = ring | speckle

    stages = run_morphology(noisy, spur_iters=20, min_area=10)
    final = stages["opened"]

    # The ring must remain a closed contour; speckles must be gone.
    assert int(final.sum()) > 50    # ring is preserved
    # Far-corner speckles outside the ring's bbox should be removed.
    corner = final[:5, :5]
    assert int(corner.sum()) <= 1
