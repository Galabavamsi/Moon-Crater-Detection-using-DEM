"""Match detected craters to a reference catalog.

A detection ``D`` is allowed to match a reference ``R`` iff:

* the great-circle distance between centres is at most
  ``alpha * mean(R.radius, D.radius)``, AND
* the diameter ratio satisfies
  ``|D.diameter - R.diameter| / R.diameter <= beta``.

We provide two solvers:

* ``match_greedy``    — sort references by descending diameter, take the
  closest valid detection for each.  Fast, used in much of the literature
  including Zhou et al. (2018, sec. 4).
* ``match_hungarian`` — globally optimal bipartite assignment via
  ``scipy.optimize.linear_sum_assignment``.  Used as a baseline / sanity
  check; the choice rarely changes Q by more than a few tenths of a
  percent in practice.

Distances are computed with the great-circle (haversine) formula on the
lunar sphere ``R = 1737.4 km`` so the matcher is correct on cylindrical
projections and at any latitude.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy.optimize import linear_sum_assignment

MOON_RADIUS_KM = 1737.4


@dataclass
class MatchConfig:
    """Tolerances for a (D, R) pair to be considered a match."""
    alpha: float = 0.50    # max centre offset, in units of mean radius
    beta: float = 0.50     # max relative diameter mismatch
    moon_radius_km: float = MOON_RADIUS_KM


@dataclass
class MatchResult:
    """Outcome of a matching run.

    Attributes
    ----------
    tp_pairs
        ``[(detected_idx, reference_idx), ...]`` for the matched (TP) pairs.
    fp_indices
        Indices into ``detected`` that did NOT match any reference (FP).
    fn_indices
        Indices into ``reference`` that did NOT match any detection (FN).
    """
    tp_pairs: list[tuple[int, int]]
    fp_indices: list[int]
    fn_indices: list[int]

    @property
    def tp(self) -> int:
        return len(self.tp_pairs)

    @property
    def fp(self) -> int:
        return len(self.fp_indices)

    @property
    def fn(self) -> int:
        return len(self.fn_indices)


# ----------------------------------------------------------------------------
# Geometry
# ----------------------------------------------------------------------------


def great_circle_distance_km(
    lon1: np.ndarray, lat1: np.ndarray,
    lon2: np.ndarray, lat2: np.ndarray,
    *,
    radius_km: float = MOON_RADIUS_KM,
) -> np.ndarray:
    """Great-circle distance in km between two arrays of (lon, lat) in degrees."""
    lon1r = np.deg2rad(lon1)
    lat1r = np.deg2rad(lat1)
    lon2r = np.deg2rad(lon2)
    lat2r = np.deg2rad(lat2)
    dlon = lon2r - lon1r
    dlat = lat2r - lat1r
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1r) * np.cos(lat2r) * np.sin(dlon / 2) ** 2
    c = 2.0 * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))
    return radius_km * c


def pairwise_distance_km(
    lon_a: np.ndarray, lat_a: np.ndarray,
    lon_b: np.ndarray, lat_b: np.ndarray,
    *,
    radius_km: float = MOON_RADIUS_KM,
) -> np.ndarray:
    """All-pairs ``(N_a, N_b)`` great-circle distance matrix in km."""
    if len(lon_a) == 0 or len(lon_b) == 0:
        return np.zeros((len(lon_a), len(lon_b)), dtype=np.float64)
    Lon_a = lon_a[:, None]
    Lat_a = lat_a[:, None]
    Lon_b = lon_b[None, :]
    Lat_b = lat_b[None, :]
    return great_circle_distance_km(Lon_a, Lat_a, Lon_b, Lat_b, radius_km=radius_km)


# ----------------------------------------------------------------------------
# Match validity matrix
# ----------------------------------------------------------------------------


def _valid_and_cost(
    det_lon, det_lat, det_diam,
    ref_lon, ref_lat, ref_diam,
    cfg: MatchConfig,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute the validity mask and cost matrix for all (det, ref) pairs.

    The cost is a normalised distance (centre offset / mean radius) so that
    the Hungarian solver treats centre and diameter consistently.  Invalid
    pairs receive ``+inf`` cost and ``False`` validity.
    """
    n_d = len(det_lon)
    n_r = len(ref_lon)
    if n_d == 0 or n_r == 0:
        return np.zeros((n_d, n_r), dtype=bool), np.zeros((n_d, n_r))

    dist = pairwise_distance_km(
        det_lon, det_lat, ref_lon, ref_lat, radius_km=cfg.moon_radius_km
    )

    det_r = (det_diam / 2.0)[:, None]
    ref_r = (ref_diam / 2.0)[None, :]
    mean_r = 0.5 * (det_r + ref_r)
    diam_ratio = np.abs(det_diam[:, None] - ref_diam[None, :]) / np.maximum(
        ref_diam[None, :], 1e-12
    )

    valid = (dist <= cfg.alpha * mean_r) & (diam_ratio <= cfg.beta)
    cost = dist / np.maximum(mean_r, 1e-12)
    cost[~valid] = np.inf
    return valid, cost


# ----------------------------------------------------------------------------
# Greedy
# ----------------------------------------------------------------------------


def match_greedy(
    det_lon, det_lat, det_diam,
    ref_lon, ref_lat, ref_diam,
    *, cfg: MatchConfig | None = None,
) -> MatchResult:
    """Greedy reference-priority matching.

    Iterates references in **descending diameter order**: for each, picks the
    closest unused detection that satisfies (alpha, beta).  Larger reference
    craters are matched first so that a small detection cannot "steal" a
    nearby tiny reference and leave a large one unmatched.
    """
    cfg = cfg or MatchConfig()
    det_lon = np.asarray(det_lon); det_lat = np.asarray(det_lat); det_diam = np.asarray(det_diam)
    ref_lon = np.asarray(ref_lon); ref_lat = np.asarray(ref_lat); ref_diam = np.asarray(ref_diam)

    n_d = len(det_lon); n_r = len(ref_lon)
    valid, cost = _valid_and_cost(det_lon, det_lat, det_diam, ref_lon, ref_lat, ref_diam, cfg)

    used_d = np.zeros(n_d, dtype=bool)
    used_r = np.zeros(n_r, dtype=bool)
    pairs: list[tuple[int, int]] = []

    if n_r > 0 and n_d > 0:
        ref_order = np.argsort(-ref_diam)   # largest first
        for j in ref_order:
            col = cost[:, j].copy()
            col[used_d] = np.inf
            col[~valid[:, j]] = np.inf
            if not np.isfinite(col).any():
                continue
            i = int(np.argmin(col))
            pairs.append((i, int(j)))
            used_d[i] = True
            used_r[j] = True

    fp = [i for i in range(n_d) if not used_d[i]]
    fn = [j for j in range(n_r) if not used_r[j]]
    return MatchResult(tp_pairs=pairs, fp_indices=fp, fn_indices=fn)


# ----------------------------------------------------------------------------
# Hungarian
# ----------------------------------------------------------------------------


def match_hungarian(
    det_lon, det_lat, det_diam,
    ref_lon, ref_lat, ref_diam,
    *, cfg: MatchConfig | None = None,
) -> MatchResult:
    """Globally optimal bipartite matching by minimum total cost."""
    cfg = cfg or MatchConfig()
    det_lon = np.asarray(det_lon); det_lat = np.asarray(det_lat); det_diam = np.asarray(det_diam)
    ref_lon = np.asarray(ref_lon); ref_lat = np.asarray(ref_lat); ref_diam = np.asarray(ref_diam)

    n_d = len(det_lon); n_r = len(ref_lon)
    valid, cost = _valid_and_cost(det_lon, det_lat, det_diam, ref_lon, ref_lat, ref_diam, cfg)

    if n_d == 0 or n_r == 0:
        return MatchResult(
            tp_pairs=[],
            fp_indices=list(range(n_d)),
            fn_indices=list(range(n_r)),
        )

    # Pad to a square matrix so the Hungarian solver allows leftovers (rows
    # or columns assigned to a virtual node carry zero contribution).
    n = max(n_d, n_r)
    big = np.full((n, n), 1e9, dtype=np.float64)
    finite_mask = np.isfinite(cost)
    big[:n_d, :n_r] = np.where(finite_mask, cost, 1e9)

    row_ind, col_ind = linear_sum_assignment(big)
    pairs: list[tuple[int, int]] = []
    used_d = np.zeros(n_d, dtype=bool)
    used_r = np.zeros(n_r, dtype=bool)
    for r_i, c_i in zip(row_ind, col_ind, strict=True):
        if r_i < n_d and c_i < n_r and finite_mask[r_i, c_i]:
            pairs.append((int(r_i), int(c_i)))
            used_d[r_i] = True
            used_r[c_i] = True

    fp = [i for i in range(n_d) if not used_d[i]]
    fn = [j for j in range(n_r) if not used_r[j]]
    return MatchResult(tp_pairs=pairs, fp_indices=fp, fn_indices=fn)


# ----------------------------------------------------------------------------
# Dispatcher
# ----------------------------------------------------------------------------


def match_catalogs(
    det_lon, det_lat, det_diam,
    ref_lon, ref_lat, ref_diam,
    *,
    method: Literal["greedy", "hungarian"] = "greedy",
    cfg: MatchConfig | None = None,
) -> MatchResult:
    """Single entry point: dispatch to greedy or Hungarian matching."""
    if method == "greedy":
        return match_greedy(det_lon, det_lat, det_diam, ref_lon, ref_lat, ref_diam, cfg=cfg)
    if method == "hungarian":
        return match_hungarian(det_lon, det_lat, det_diam, ref_lon, ref_lat, ref_diam, cfg=cfg)
    raise ValueError(f"unknown match method: {method}")
