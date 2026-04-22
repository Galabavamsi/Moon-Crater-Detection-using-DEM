"""Evaluation: catalog loaders, matching, metrics, Fig. 12 visualisation."""

from .catalog import (
    CraterRecord,
    filter_to_roi,
    load_generic_csv,
    load_lu60645,
    load_robbins_2018,
    records_to_arrays,
)
from .matcher import (
    MOON_RADIUS_KM,
    MatchConfig,
    MatchResult,
    great_circle_distance_km,
    match_catalogs,
    match_greedy,
    match_hungarian,
    pairwise_distance_km,
)
from .calibrate import SweepRow, best_by_q, format_table, sweep_match_tolerances
from .metrics import Metrics, compute_metrics
from .visualize import render_fig12

__all__ = [
    "CraterRecord",
    "MOON_RADIUS_KM",
    "MatchConfig",
    "MatchResult",
    "Metrics",
    "SweepRow",
    "best_by_q",
    "compute_metrics",
    "format_table",
    "filter_to_roi",
    "great_circle_distance_km",
    "load_generic_csv",
    "load_lu60645",
    "load_robbins_2018",
    "match_catalogs",
    "match_greedy",
    "match_hungarian",
    "pairwise_distance_km",
    "records_to_arrays",
    "render_fig12",
    "sweep_match_tolerances",
]
