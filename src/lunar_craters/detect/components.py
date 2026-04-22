"""Connected-component labelling and arc extraction for the rim mask.

After morphology, the cleaned mask is a sparse set of 1-pixel-wide skeleton
fragments — each (ideally) a closed or partial crater rim. We label them
with 8-connectivity and expose two convenience helpers to extract per-
component pixel coordinates ready for the circle fitters.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

import numpy as np
import scipy.ndimage as ndi


_8CONN_STRUCT = np.ones((3, 3), dtype=int)


@dataclass
class Component:
    """A single connected component extracted from the rim skeleton."""

    label: int
    n_pixels: int
    rows: np.ndarray   # int32 row indices
    cols: np.ndarray   # int32 column indices
    bbox: tuple[int, int, int, int]   # (row_min, row_max, col_min, col_max)

    @property
    def points_xy(self) -> np.ndarray:
        """Return points as ``(N, 2)`` array of ``[col, row]`` (x, y)."""
        return np.column_stack([self.cols.astype(np.float64), self.rows.astype(np.float64)])


def label_components(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """Label foreground components with 8-connectivity. Returns ``(labels, n)``."""
    if mask.dtype != bool and mask.dtype != np.uint8:
        mask = mask.astype(bool)
    labels, n = ndi.label(mask, structure=_8CONN_STRUCT)
    return labels, int(n)


def iter_components(
    labels: np.ndarray,
    n_components: int,
    *,
    min_pixels: int = 1,
) -> Iterator[Component]:
    """Yield each connected component as a :class:`Component`.

    Components with fewer than ``min_pixels`` pixels are skipped. Bounding
    boxes are inclusive on the lower bound and exclusive on the upper bound
    to match Python slicing semantics.
    """
    if n_components == 0:
        return
    # ndi.find_objects returns one slice per label (1-indexed), or None if
    # the label is missing.  We use it for the bbox; pixel lists come from
    # np.argwhere on the cropped subarray (much cheaper than scanning the
    # whole raster per component on large rasters).
    objects = ndi.find_objects(labels)
    for label_id, sl in enumerate(objects, start=1):
        if sl is None:
            continue
        sub = labels[sl] == label_id
        n_pix = int(sub.sum())
        if n_pix < min_pixels:
            continue
        rs, cs = np.nonzero(sub)
        rs = rs + sl[0].start
        cs = cs + sl[1].start
        bbox = (int(sl[0].start), int(sl[0].stop), int(sl[1].start), int(sl[1].stop))
        yield Component(
            label=label_id,
            n_pixels=n_pix,
            rows=rs.astype(np.int32),
            cols=cs.astype(np.int32),
            bbox=bbox,
        )


def arc_completeness(
    points_xy: np.ndarray,
    cx: float,
    cy: float,
    *,
    n_bins: int = 36,
) -> float:
    """Estimate the fraction of the full circle's azimuth covered by points.

    Bins the angular coordinate ``atan2(y - cy, x - cx)`` of every point
    into ``n_bins`` equal-width sectors; returns the fraction of bins that
    contain at least one point.  Closed rims yield ``1.0``; an arc of one
    quadrant yields ``~0.25``.  This is a coarse but robust proxy for how
    much of the circle is actually supported by the skeleton — used to drop
    fits that latched onto a small partial arc.
    """
    if len(points_xy) == 0:
        return 0.0
    dx = points_xy[:, 0] - cx
    dy = points_xy[:, 1] - cy
    theta = np.arctan2(dy, dx)
    bin_idx = np.floor((theta + np.pi) / (2 * np.pi) * n_bins).astype(int)
    bin_idx = np.clip(bin_idx, 0, n_bins - 1)
    return float(np.unique(bin_idx).size) / n_bins
