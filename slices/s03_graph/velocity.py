"""Velocity metrics for Mittified Monitor — tasks 25, 27, 28.

Breakout performance, 1st-hour acceleration, and the comment/share
authenticity check that separates a genuine audience eruption from a paid
boost or bot traffic. Pure arithmetic only — no I/O, no network.

Weights and thresholds are module constants so they can be inspected and
overridden in plain text (SOP task 16); they are NOT tuned per creator.
"""

from __future__ import annotations

from .baselines import median

# --- task 27: 1st-hour acceleration window (minutes after upload) ---------
ACCEL_MIN_AGE_MIN = 15
ACCEL_MAX_AGE_MIN = 60

# --- task 28: authenticity bands -------------------------------------------
# Plausible human comment-to-view ratio band. Below the floor with big views
# looks bought; above the ceiling looks like a comment-bait stunt.
COMMENT_RATIO_FLOOR = 0.0005   # 1 comment per 2,000 views
COMMENT_RATIO_GENUINE = 0.001  # 1 comment per 1,000 views
COMMENT_RATIO_CEILING = 0.05   # 1 comment per 20 views
# Views at/above this with a sub-floor comment ratio count as suspicious.
SUSPICIOUS_MIN_VIEWS = 50_000
# Share velocity at/above half the channel's baseline hourly shares is healthy.
SHARE_RATIO_HEALTHY = 0.5

AUTHENTICITY_WEIGHTS = {"comment_ratio": 0.6, "share_velocity": 0.4}


def views_per_hour(views: float, age_minutes: float) -> float:
    """Views per hour; 0.0 when the age is not a positive number."""
    if age_minutes <= 0 or views <= 0:
        return 0.0
    return views / (age_minutes / 60.0)


def breakout_score(views: float, age_minutes: float, baseline_median_views: float) -> float:
    """Task 25: views-per-hour divided by the channel's rolling 20-video
    median. A 15k-subscriber creator hitting 120k views scores far above a
    stale mega-channel whose median is already enormous. 0.0 with no baseline.
    """
    if baseline_median_views <= 0:
        return 0.0
    return views_per_hour(views, age_minutes) / baseline_median_views


def baseline_rate_per_min(history: list[dict]) -> float:
    """Median views-per-minute across a channel's past videos.

    Each history item is {"views": int, "age_min": int} measured at the same
    age the acceleration check will use. Median (never mean) so one old viral
    fluke cannot inflate the rate.
    """
    rates = [h["views"] / max(float(h["age_min"]), 1.0) for h in history if h.get("views", 0) > 0]
    return median(rates)


def first_hour_acceleration(views: float, age_minutes: float, baseline_rate_per_min: float) -> float | None:
    """Task 27: views / (age_min * channel_baseline_rate).

    Only defined for ages 15–60 minutes. Earlier the counts are too noisy to
    trust; later the video is no longer in its first hour, so callers must
    use the breakout score instead. Returns None outside the window or with
    no usable baseline rate.
    """
    if not (ACCEL_MIN_AGE_MIN <= age_minutes <= ACCEL_MAX_AGE_MIN):
        return None
    if baseline_rate_per_min <= 0:
        return None
    return views / (age_minutes * baseline_rate_per_min)


def comment_to_view_ratio(comments: int, views: int) -> float:
    """Comments per view; 0.0 when there are no views to divide by."""
    if views <= 0:
        return 0.0
    return comments / views


def authenticity(views: int, comments: int, shares_first_hour: int,
                 share_baseline_per_hour: float) -> dict:
    """Task 28: separate genuine eruption from paid boost / bot traffic.

    Returns a dict with the raw ratios, a 0..1 score, flags, and a verdict:
    "genuine" | "uncertain" | "suspicious". The score blends the comment
    ratio (60%) and early share velocity (40%); the verdict is rule-based so
    a single red flag is never averaged away.
    """
    ratio = comment_to_view_ratio(comments, views)
    share_ratio = (shares_first_hour / share_baseline_per_hour
                   if share_baseline_per_hour > 0 else 0.0)

    # Normalise each signal into 0..1.
    comment_signal = min(ratio / COMMENT_RATIO_GENUINE, 1.0) if ratio > 0 else 0.0
    share_signal = min(share_ratio / SHARE_RATIO_HEALTHY, 1.0) if share_ratio > 0 else 0.0
    score = round(
        AUTHENTICITY_WEIGHTS["comment_ratio"] * comment_signal
        + AUTHENTICITY_WEIGHTS["share_velocity"] * share_signal, 3)

    flags: list[str] = []
    if views >= SUSPICIOUS_MIN_VIEWS and ratio < COMMENT_RATIO_FLOOR:
        flags.append("low_comment_ratio")
    if share_baseline_per_hour > 0 and share_ratio < SHARE_RATIO_HEALTHY:
        flags.append("low_share_velocity")
    if ratio > COMMENT_RATIO_CEILING:
        flags.append("comment_bait_ceiling")
    if ratio >= COMMENT_RATIO_GENUINE and share_ratio >= SHARE_RATIO_HEALTHY:
        flags.append("genuine_eruption")

    if "low_comment_ratio" in flags:
        verdict = "suspicious"
    elif "genuine_eruption" in flags:
        verdict = "genuine"
    else:
        verdict = "uncertain"

    return {
        "score": score,
        "comment_to_view_ratio": round(ratio, 6),
        "share_ratio": round(share_ratio, 3),
        "flags": flags,
        "verdict": verdict,
    }
