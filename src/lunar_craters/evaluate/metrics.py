"""Detection-quality metrics matching Zhou et al. (2018, sec. 4).

The paper uses three figures of merit:

* **D** (detection rate)  = TP / (TP + FN)         — recall.
* **B** (branching factor) = FP / TP               — paper's "false alarm
  rate per real crater".
* **Q** (overall quality)  = TP / (TP + FP + FN)   — Jaccard / IoU.

We additionally expose **precision = TP / (TP + FP)** and **F1** for the
broader literature audience, plus a unified :class:`Metrics` dataclass
that wraps all of them.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .matcher import MatchResult


@dataclass
class Metrics:
    """Aggregate evaluation result on a single ROI."""
    tp: int
    fp: int
    fn: int
    detection_rate: float    # D = recall
    branching_factor: float  # B = FP / TP
    quality: float           # Q = TP / (TP + FP + FN)
    precision: float
    recall: float
    f1: float

    def as_dict(self) -> dict:
        return asdict(self)

    def pretty(self) -> str:
        return (
            f"TP={self.tp:5d}  FP={self.fp:5d}  FN={self.fn:5d}  | "
            f"D={self.detection_rate:6.3f}  B={self.branching_factor:6.3f}  "
            f"Q={self.quality:6.3f}  P={self.precision:6.3f}  R={self.recall:6.3f}  "
            f"F1={self.f1:6.3f}"
        )


def compute_metrics(result: MatchResult) -> Metrics:
    """Derive D / B / Q (+ precision / recall / F1) from a MatchResult."""
    tp = result.tp
    fp = result.fp
    fn = result.fn

    detection_rate = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    branching_factor = fp / tp if tp > 0 else float("inf") if fp > 0 else 0.0
    quality = tp / (tp + fp + fn) if (tp + fp + fn) > 0 else 0.0
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = detection_rate
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    return Metrics(
        tp=tp, fp=fp, fn=fn,
        detection_rate=detection_rate,
        branching_factor=branching_factor,
        quality=quality,
        precision=precision, recall=recall, f1=f1,
    )
