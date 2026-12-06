"""Task 95 — lead_minutes and win/loss vs Khabri 2.0 / Soomro Says.

lead_minutes = competitor_upload_ts - mittified_upload_ts (in minutes).
Positive means Mittified led by that many minutes (a win); negative
means the competitor published first. The 1.5x+ breakout trigger flags stories whose
Mittified views are >= 1.5x the competitor's typical video, and the
upstream surface that broke the winner first gets its weight promoted.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .learning import Weights

COMPETITORS = ("Khabri 2.0", "Soomro Says")
BREAKOUT_MULTIPLIER = 1.5
FIRST_SURFACE_BOOST = 1.10


@dataclass
class RaceRecord:
    """One story raced against one competitor (slice-local)."""
    story_id: str
    competitor: str  # "Khabri 2.0" | "Soomro Says"
    competitor_upload_ts: str = ""   # ISO-8601; "" = never covered it
    mittified_upload_ts: str = ""    # ISO-8601; "" = not published yet
    competitor_views: int | None = None
    mittified_views: int | None = None
    first_surface: str = ""  # platform whose receipt broke the story first


def _parse(ts: str):
    if not ts:
        return None
    return datetime.fromisoformat(ts)


def lead_minutes(rec: RaceRecord) -> float | None:
    """competitor_upload_ts - mittified_upload_ts, in minutes.

    None when either timestamp is missing (race not run yet). Positive =
    Mittified led by that many minutes; negative = competitor was first.
    """
    comp = _parse(rec.competitor_upload_ts)
    ours = _parse(rec.mittified_upload_ts)
    if comp is None or ours is None:
        return None
    return (comp - ours).total_seconds() / 60.0


def win_loss(rec: RaceRecord) -> str:
    """win | loss | uncontested | pending (task 95)."""
    if not rec.competitor_upload_ts:
        return "uncontested"  # competitor never covered it
    if not rec.mittified_upload_ts:
        return "pending"  # we have not published yet
    minutes = lead_minutes(rec)
    return "win" if minutes is not None and minutes > 0 else "loss"


def is_breakout(rec: RaceRecord, competitor_median_views: float) -> bool:
    """True when our views are >= 1.5x the competitor's typical video."""
    if rec.mittified_views is None or competitor_median_views <= 0:
        return False
    return rec.mittified_views >= BREAKOUT_MULTIPLIER * competitor_median_views


def promote_first_surface(weights: Weights, rec: RaceRecord) -> dict:
    """Boost the weight of the surface that broke the winner first.

    Only applies on a win; returns {feature: (old, new)} or {}.
    """
    if win_loss(rec) != "win" or not rec.first_surface:
        return {}
    from .learning import _clamp

    feature = f"platform:{rec.first_surface.strip().lower()}"
    old = weights.get(feature)
    new = _clamp(old * FIRST_SURFACE_BOOST)
    weights.features[feature] = new
    weights.save()
    return {feature: (old, new)}
