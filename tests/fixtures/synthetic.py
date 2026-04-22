"""Synthetic DEM fixtures: Gaussian-bowl "craters" on a flat background.

Used by the unit tests as the smallest deterministic ground truth.  The bowl
shape mirrors the schematic profile shown in the paper's Fig. 7 (a smooth
negative lobe with an optional positive rim bulge).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np


@dataclass
class SyntheticCrater:
    """A single synthetic crater parameterized in pixel coordinates."""

    cx: float
    cy: float
    diameter: float
    depth: float = 200.0         # bowl depth, meters
    rim_height: float = 30.0     # rim bulge above baseline, meters


def make_crater_dem(
    shape: tuple[int, int] = (256, 256),
    craters: Iterable[SyntheticCrater] = (),
    base_elevation: float = 0.0,
    noise_std: float = 0.0,
    rng: np.random.Generator | None = None,
) -> np.ndarray:
    """Create a synthetic DEM in metres with Gaussian-bowl craters.

    Each crater contributes:

    *   bowl:   ``-depth * exp(-r^2 / (2 * sigma_bowl^2))``  with
        ``sigma_bowl = diameter / 4``
    *   rim:    ``+rim_height * exp(-(r - R)^2 / (2 * sigma_rim^2))``
        with ``R = diameter / 2`` and ``sigma_rim = diameter / 12``

    Parameters
    ----------
    shape
        ``(rows, cols)`` of the output DEM.
    craters
        Iterable of :class:`SyntheticCrater` definitions.
    base_elevation
        Constant elevation offset, in metres.
    noise_std
        Gaussian noise standard deviation, in metres (set to 0 for determinism).
    rng
        Optional numpy random generator (ignored if ``noise_std == 0``).
    """
    rng = rng or np.random.default_rng(0)
    h, w = shape
    y_grid, x_grid = np.mgrid[:h, :w].astype(np.float32)
    dem = np.full(shape, base_elevation, dtype=np.float32)

    for c in craters:
        dx = x_grid - c.cx
        dy = y_grid - c.cy
        r = np.sqrt(dx * dx + dy * dy)
        sigma_bowl = max(c.diameter / 4.0, 1.0)
        dem -= np.float32(c.depth) * np.exp(-(r * r) / np.float32(2.0 * sigma_bowl**2))
        if c.rim_height != 0.0:
            R = c.diameter / 2.0
            sigma_rim = max(c.diameter / 12.0, 0.5)
            dem += np.float32(c.rim_height) * np.exp(
                -((r - R) ** 2) / np.float32(2.0 * sigma_rim**2)
            )
    if noise_std > 0:
        dem += rng.normal(0.0, noise_std, size=shape).astype(np.float32)
    return dem
