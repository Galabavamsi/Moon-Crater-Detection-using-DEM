"""Binary-morphology pipeline for the SP candidate mask (paper §2.3).

The paper's morphology chain (in order) is:

1.  **Closing** with a "+" structuring element (3x3) — fills 1-pixel gaps.
2.  **Thinning** until convergence — collapses 8-connected lines to one
    pixel wide.
3.  **Bridge** — restores single-pixel breaks where a 0 sits between two
    *otherwise-disconnected* foreground pixels (MATLAB ``bwmorph 'bridge'``).
4.  **Spur removal** (iterated) — prunes single-pixel dangling endpoints
    (MATLAB ``bwmorph 'spur'``).
5.  **Area opening** — drops connected components with fewer than ``P``
    pixels (MATLAB ``bwareaopen``).

These are the standard MATLAB-style ``bwmorph`` operations. ``thin`` and
``area_open`` are 1:1 with ``skimage`` primitives; ``bridge`` and ``spur``
are not directly exposed by ``skimage``, so we implement them with a
3x3 lookup-table (LUT) approach that matches the MATLAB definitions.

All functions accept and return **boolean** 2-D arrays.
"""
from __future__ import annotations

import numpy as np
import scipy.ndimage as ndi
from skimage.morphology import remove_small_objects, thin


# ----------------------------------------------------------------------------
# Structuring elements
# ----------------------------------------------------------------------------

#: 3x3 plus-shaped structuring element used by the paper for closing.
SE_PLUS_3X3 = np.array(
    [
        [0, 1, 0],
        [1, 1, 1],
        [0, 1, 0],
    ],
    dtype=bool,
)

#: 3x3 square structuring element (8-connectivity neighbourhood).
SE_SQUARE_3X3 = np.ones((3, 3), dtype=bool)


# ----------------------------------------------------------------------------
# Operation 1: closing
# ----------------------------------------------------------------------------


def closing(mask: np.ndarray, structure: np.ndarray = SE_PLUS_3X3) -> np.ndarray:
    """Binary closing with a configurable SE (defaults to the paper's "+")."""
    return ndi.binary_closing(_as_bool(mask), structure=structure).astype(bool)


# ----------------------------------------------------------------------------
# Operation 2: thinning (skeletonisation)
# ----------------------------------------------------------------------------


def thin_to_skeleton(mask: np.ndarray, max_iter: int | None = None) -> np.ndarray:
    """Iteratively thin until convergence (or up to ``max_iter`` passes).

    Wraps :func:`skimage.morphology.thin`, which is the equivalent of MATLAB
    ``bwmorph(im, 'thin', Inf)``.
    """
    return thin(_as_bool(mask), max_num_iter=max_iter).astype(bool)


# ----------------------------------------------------------------------------
# Operation 3: bridge
# ----------------------------------------------------------------------------

# 8-neighbourhood positional weights; the centre is *excluded* so that the
# code in [0, 256) encodes the eight-bit neighbour pattern.
_NEIGHBOR_WEIGHTS = np.array(
    [
        [1, 2, 4],
        [8, 0, 16],
        [32, 64, 128],
    ],
    dtype=np.uint8,
)


def _build_bridge_lut() -> np.ndarray:
    """LUT mapping each 8-neighbour pattern to 1 if the centre needs bridging.

    Bridging applies to a *background* (0-valued) cell whose foreground
    neighbours form **two or more** connected components when considered
    inside the 3x3 window with the centre excluded.  This matches the
    MATLAB ``bwmorph(im, 'bridge')`` definition.
    """
    lut = np.zeros(256, dtype=np.uint8)
    bit_positions = [(0, 0), (0, 1), (0, 2), (1, 0), (1, 2), (2, 0), (2, 1), (2, 2)]
    for code in range(256):
        window = np.zeros((3, 3), dtype=np.uint8)
        for k, (r, c) in enumerate(bit_positions):
            if code & (1 << k):
                window[r, c] = 1
        # Centre stays 0; count 8-connected components of the 1s.
        _, n_comp = ndi.label(window, structure=np.ones((3, 3), dtype=int))
        if n_comp >= 2:
            lut[code] = 1
    return lut


_BRIDGE_LUT = _build_bridge_lut()


def bridge(mask: np.ndarray) -> np.ndarray:
    """Bridge unconnected single-pixel gaps (``bwmorph 'bridge'`` parity).

    A 0-valued pixel whose 8-neighbour pattern (centre excluded) contains
    two or more disjoint foreground components is flipped to 1.  Foreground
    pixels are left untouched.
    """
    m = _as_bool(mask).astype(np.uint8)
    code = ndi.convolve(m, _NEIGHBOR_WEIGHTS, mode="constant", cval=0)
    needs_bridge = _BRIDGE_LUT[code].astype(bool)
    return (m.astype(bool) | (needs_bridge & ~m.astype(bool)))


# ----------------------------------------------------------------------------
# Operation 4: spur removal (iterated endpoint pruning)
# ----------------------------------------------------------------------------

_NEIGHBOR_COUNT_KERNEL = np.array(
    [
        [1, 1, 1],
        [1, 0, 1],
        [1, 1, 1],
    ],
    dtype=np.uint8,
)


def spur(mask: np.ndarray, max_iter: int | None = 20) -> np.ndarray:
    """Iteratively remove single-pixel endpoints.

    An endpoint is a foreground pixel with exactly **one** foreground
    8-neighbour. Each pass removes all current endpoints simultaneously;
    iteration stops when none remain or after ``max_iter`` passes.
    Pass ``max_iter=None`` to iterate to convergence.
    """
    out = _as_bool(mask).astype(np.uint8)
    iters = max_iter if max_iter is not None else 10_000
    for _ in range(iters):
        n_neighbors = ndi.convolve(
            out, _NEIGHBOR_COUNT_KERNEL, mode="constant", cval=0
        )
        endpoints = (out == 1) & (n_neighbors == 1)
        if not endpoints.any():
            break
        out[endpoints] = 0
    return out.astype(bool)


# ----------------------------------------------------------------------------
# Operation 5: area opening
# ----------------------------------------------------------------------------


def area_open(mask: np.ndarray, min_size: int) -> np.ndarray:
    """Remove connected components smaller than ``min_size`` pixels (8-conn)."""
    m = _as_bool(mask)
    if min_size <= 1:
        return m
    # ``min_size`` is being deprecated in favour of ``max_size`` in skimage 2.x;
    # we keep ``min_size`` for now because semantics are identical on the
    # versions we support and it reads more naturally for "drop small
    # components".  Suppressed FutureWarning is logged in DECISIONS.md if it
    # ever becomes a hard break.
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        return remove_small_objects(m, min_size=int(min_size), connectivity=2)


# ----------------------------------------------------------------------------
# Full chain
# ----------------------------------------------------------------------------


def run_morphology(
    sp_mask: np.ndarray,
    *,
    closing_se: np.ndarray = SE_PLUS_3X3,
    do_thin: bool = True,
    do_bridge: bool = True,
    spur_iters: int | None = 20,
    min_area: int = 20,
) -> dict[str, np.ndarray]:
    """Run the full paper-§2.3 morphology chain on the SP candidate mask.

    Returns a dictionary with the intermediate result *after each stage*,
    so the QA visualizer can show the cleanup progression. Keys:
    ``closed``, ``thinned``, ``bridged``, ``spurred``, ``opened`` (final).
    """
    closed = closing(sp_mask, structure=closing_se)
    thinned = thin_to_skeleton(closed) if do_thin else closed
    bridged = bridge(thinned) if do_bridge else thinned
    spurred = spur(bridged, max_iter=spur_iters)
    opened = area_open(spurred, min_size=min_area)
    return {
        "closed": closed,
        "thinned": thinned,
        "bridged": bridged,
        "spurred": spurred,
        "opened": opened,
    }


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------


def _as_bool(arr: np.ndarray) -> np.ndarray:
    if arr.ndim != 2:
        raise ValueError("mask must be 2-D")
    # Accept cupy arrays transparently: morphology runs on CPU because
    # `bridge`/`spur` are LUT-based and have no published GPU equivalent.
    # The cupy → numpy copy is cheap relative to the chain itself.
    if type(arr).__module__.startswith("cupy"):
        arr = arr.get()  # type: ignore[union-attr]
    if arr.dtype == bool:
        return np.asarray(arr)
    return np.asarray(arr).astype(bool, copy=False)
