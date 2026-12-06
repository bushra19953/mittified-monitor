"""Task 40 — surface rising regional/niche creators when breakout velocity
crosses Pakistani/Indian commentary thresholds.

Niches: gaming, esports, rap, music, podcasts, lifestyle, local news, civic.
Velocity is the task-27 formula (views / (age_min * baseline_rate)),
reimplemented here so this slice does not depend on s03 existing yet.
Thresholds are plain data (defaults below) so Zubair can retune them without
touching code; the pipeline accepts an override table.
"""

from __future__ import annotations

from .models import RecruitmentCandidate

# Breakout-velocity multiples over a creator's own baseline rate, per niche.
NICHE_THRESHOLDS: dict[str, float] = {
    "gaming": 3.0,
    "esports": 3.0,
    "rap": 2.5,
    "music": 2.5,
    "podcasts": 2.5,
    "lifestyle": 2.0,
    "local_news": 2.0,
    "civic": 2.0,
}

REGIONS = ("PK", "IN", "PK/IN")


def breakout_velocity(views: float, age_min: float, baseline_rate: float) -> float:
    """views / (age_min * baseline_rate). Zero/negative inputs -> 0.0."""
    if age_min <= 0 or baseline_rate <= 0:
        return 0.0
    return views / (age_min * baseline_rate)


def surface_regional_risers(
    candidates: list[RecruitmentCandidate],
    thresholds: dict[str, float] | None = None,
) -> list[RecruitmentCandidate]:
    """Return candidates whose breakout velocity crosses their niche's
    threshold, in a PK/IN region, ranked by velocity descending.

    Candidates with an unknown niche, no region, or velocity below threshold
    are not surfaced. Input order is irrelevant; inputs are untouched.
    """
    table = thresholds if thresholds is not None else NICHE_THRESHOLDS
    out = []
    for cand in candidates:
        threshold = table.get((cand.niche or "").lower())
        if threshold is None:
            continue
        if (cand.region or "") not in REGIONS:
            continue
        if cand.velocity < threshold:
            continue
        out.append(cand)
    out.sort(key=lambda c: -c.velocity)
    return out
