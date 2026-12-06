"""Robust baselines for Mittified Monitor — task 26.

Median + median absolute deviation (MAD) only. Mean and standard deviation
are banned here: one old viral fluke must never hide a small creator's real
baseline. All functions are pure (no I/O, no network) so they are trivially
testable with fixtures.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass

# Rolling window for channel baselines (task 25: rolling 20-video median).
ROLLING_WINDOW = 20

# Floor under MAD so a zero-spread baseline cannot divide by zero.
MAD_FLOOR = 1.0


@dataclass(frozen=True)
class Baseline:
    """Median/MAD summary of a channel's recent video view counts."""

    median_views: float
    mad_views: float
    n: int

    def robust_zscore(self, value: float) -> float:
        """How many MADs `value` sits from the median (0 when identical).

        MAD of 0 means every sampled video had the same views; any different
        value is then infinitely far away, so return a large signed score
        instead of dividing by zero.
        """
        if self.n == 0:
            return 0.0
        spread = max(self.mad_views, MAD_FLOOR)
        return (value - self.median_views) / spread


def median(values: list[float]) -> float:
    """Median of `values`; 0.0 for an empty list (no data, no baseline)."""
    if not values:
        return 0.0
    return float(statistics.median(values))


def mad(values: list[float], med: float | None = None) -> float:
    """Median absolute deviation from the median; 0.0 for an empty list."""
    if not values:
        return 0.0
    centre = med if med is not None else median(values)
    return float(statistics.median([abs(v - centre) for v in values]))


def rolling_baseline(view_counts: list[float], window: int = ROLLING_WINDOW) -> Baseline:
    """Baseline from the most recent `window` videos (task 25/26).

    Only the tail of the list is used, so a creator's baseline follows their
    recent form instead of their lifetime average.
    """
    recent = list(view_counts)[-window:] if window > 0 else list(view_counts)
    med = median(recent)
    return Baseline(median_views=med, mad_views=mad(recent, med), n=len(recent))
