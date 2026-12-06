"""Task 94 — Performance feedback.

Every covered Mittified video's 48-hour and 7-day view counts feed back
into the source weights, so platforms and creators tied to flops drop
automatically. View counts arrive from the public-surface collectors
(s01); this module only consumes recorded numbers — no network calls.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from mittified_monitor.core.models import utcnow
from mittified_monitor.core.store import JsonlStore

from .learning import Weights

FLOP_FACTOR = 0.85   # flop: drop the tied platform/creator weights
HIT_FACTOR = 1.05    # hit: small lift, never a runaway
EARLY_FLOP_RATIO = 0.5  # 48h views below half the channel median


@dataclass
class VideoPerformance:
    """Recorded outcome of one covered Mittified video (slice-local)."""
    video_id: str
    lead_id: str
    creator_handle: str
    platform: str
    views_48h: int | None = None
    views_7d: int | None = None
    baseline_median_views: float = 0.0
    recorded_at: str = ""


def verdict(perf: VideoPerformance) -> str:
    """hit | flop | early-flop-warning | pending, from recorded counts."""
    if perf.views_7d is None:
        if (perf.views_48h is not None and perf.baseline_median_views > 0
                and perf.views_48h < EARLY_FLOP_RATIO * perf.baseline_median_views):
            return "early-flop-warning"
        return "pending"
    if perf.baseline_median_views > 0 and perf.views_7d < perf.baseline_median_views:
        return "flop"
    return "hit"


def velocity_ratio(perf: VideoPerformance) -> float | None:
    """7-day views divided by the channel baseline median (None if unset)."""
    if perf.views_7d is None or perf.baseline_median_views <= 0:
        return None
    return perf.views_7d / perf.baseline_median_views


def apply_performance(weights: Weights, perf: VideoPerformance,
                      store: JsonlStore | None = None) -> dict:
    """Fold one video outcome into the weights and ledger it (task 94).

    Returns {"verdict": ..., "changes": {feature: (old, new)}}.
    A flop drops the platform + creator weights; a hit lifts them slightly;
    pending/early-warning changes nothing (no verdict without 7-day data).
    """
    result = verdict(perf)
    changes: dict[str, tuple[float, float]] = {}
    if result == "flop":
        factor = FLOP_FACTOR
    elif result == "hit":
        factor = HIT_FACTOR
    else:
        factor = None
    if factor is not None:
        from .learning import _clamp

        for feature in (f"platform:{perf.platform.strip().lower()}",
                        f"creator:{perf.creator_handle.strip().lower()}"):
            old = weights.get(feature)
            new = _clamp(old * factor)
            weights.features[feature] = new
            changes[feature] = (old, new)
        weights.save()
    if store is not None:
        record = asdict(perf)
        record.setdefault("recorded_at", utcnow())
        record["verdict"] = result
        store.append(record)
    return {"verdict": result, "changes": changes}
