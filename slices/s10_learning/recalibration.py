"""Task 98 — Automatic recalibration of rising-creator velocity thresholds.

Thresholds are re-derived from real Mittified performance (covered-video
outcomes), never hand-tuned. The new threshold is the median 7-day
velocity ratio of winning videos, pulled slightly down so borderline
breakouts still surface, clamped to sane bounds, and only applied when
it moves >= 10% (hysteresis — no jitter from one good week).
"""

from __future__ import annotations

import json
import os

from mittified_monitor.core.models import data_dir

from .performance import VideoPerformance, velocity_ratio

MIN_SAMPLES = 5
CHANGE_FRACTION = 0.10   # only move the threshold on a >= 10% shift
PULL_DOWN = 0.90         # median hit ratio pulled down 10%
THRESHOLD_FLOOR = 0.5
THRESHOLD_CEILING = 10.0

DEFAULT_THRESHOLDS_PATH = os.path.join(data_dir(), "thresholds.json")


def median(values: list[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        raise ValueError("median of empty list")
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def load_thresholds(path: str | None = None) -> dict:
    path = path or DEFAULT_THRESHOLDS_PATH
    if not os.path.exists(path):
        return {"velocity_threshold": 1.5}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_thresholds(thresholds: dict, path: str | None = None) -> None:
    path = path or DEFAULT_THRESHOLDS_PATH
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(thresholds, f, ensure_ascii=False, indent=2, sort_keys=True)


def recalibrate(performances, current: float,
                 min_samples: int = MIN_SAMPLES) -> dict:
    """Recompute the velocity threshold from covered-video outcomes.

    Returns {"threshold": float, "changed": bool, "reason": str}.
    Too few samples, or a sub-10% shift, keeps the current threshold.
    """
    ratios = []
    for perf in performances or []:
        ratio = velocity_ratio(perf)
        if ratio is not None and ratio >= 1.0:
            ratios.append(ratio)
    if len(ratios) < min_samples:
        return {"threshold": current, "changed": False,
                "reason": f"only {len(ratios)} winning samples (< {min_samples})"}
    candidate = median(ratios) * PULL_DOWN
    candidate = max(THRESHOLD_FLOOR, min(THRESHOLD_CEILING, candidate))
    if abs(candidate - current) / current < CHANGE_FRACTION:
        return {"threshold": current, "changed": False,
                "reason": f"shift {candidate:.2f} vs {current:.2f} < 10%"}
    return {"threshold": round(candidate, 3), "changed": True,
            "reason": f"median winning ratio {median(ratios):.2f} "
                      f"over {len(ratios)} videos"}


def recalibrate_and_save(performances, path: str | None = None,
                         key: str = "velocity_threshold") -> dict:
    """Recalibrate from outcomes and persist the plain-text config."""
    thresholds = load_thresholds(path)
    current = float(thresholds.get(key, 1.5))
    result = recalibrate(performances, current)
    if result["changed"]:
        thresholds[key] = result["threshold"]
        save_thresholds(thresholds, path)
    return result


# --- Distribution-derived fallback (deep layer) -------------------------------
# Task 98 proper needs covered-video OUTCOMES (win/loss + view counts).
# On the live data there are none yet (0 triage decisions, 0 covered
# videos), so the honest fallback derives the spike threshold from the
# OBSERVED velocity distribution itself: median + 3*MAD of the entities'
# measured velocity ratios. It is labelled distribution-derived wherever
# it is reported, and it is replaced by the performance-derived
# ``recalibrate`` the moment real outcomes exist. Same hysteresis as
# above: only a >= 10% move changes the threshold.

DISTRIBUTION_MAD_MULTIPLIER = 3.0


def _mad(values: list[float], centre: float) -> float:
    ordered = sorted(abs(v - centre) for v in values)
    n = len(ordered)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def recalibrate_from_distribution(ratios: list[float], current: float,
                                  min_samples: int = MIN_SAMPLES) -> dict:
    """Spike threshold from the observed velocity-ratio distribution.

    Candidate = median(ratios) + 3 * MAD(ratios), clamped to
    [THRESHOLD_FLOOR, THRESHOLD_CEILING]. Ratios of None / <= 0 are not
    ratios (no-baseline entities) and are excluded. Too few samples, or
    a sub-10% shift, keeps the current threshold. The result carries
    ``source: "distribution"`` so no caller can mistake it for a
    performance-derived threshold.
    """
    clean = [float(r) for r in (ratios or []) if r is not None and float(r) > 0]
    if len(clean) < min_samples:
        return {"threshold": current, "changed": False, "source": "distribution",
                "reason": f"only {len(clean)} measured ratios (< {min_samples})"}
    centre = median(clean)
    spread = _mad(clean, centre)
    candidate = centre + DISTRIBUTION_MAD_MULTIPLIER * spread
    candidate = max(THRESHOLD_FLOOR, min(THRESHOLD_CEILING, candidate))
    if abs(candidate - current) / current < CHANGE_FRACTION:
        return {"threshold": current, "changed": False, "source": "distribution",
                "reason": f"shift {candidate:.2f} vs {current:.2f} < 10%"}
    return {"threshold": round(candidate, 3), "changed": True,
            "source": "distribution",
            "reason": f"median ratio {centre:.2f} + 3*MAD {spread:.2f} "
                      f"over {len(clean)} entities"}
