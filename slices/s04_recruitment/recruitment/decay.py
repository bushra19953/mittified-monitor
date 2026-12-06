"""Task 36 — quiet, low-yield creators decay out of active daily scanning.

No VIP protection: a creator earns its active slot through recent yield. When
a creator goes quiet, it steps down active -> demoted -> cold on its own, so
the active roster stays fast and cheap. Pure function — it returns the
transitions; the caller persists them. Nodes with no activity evidence at all
are left untouched (fail-safe: never demote on missing data).

Yield (added 2026-12-06): quietness alone misses the creator who posts daily
but always below their own median — low-yield, never quiet. Yield is the
share of recent uploads at/above the channel's own rolling 20-video median
(s03 baselines: median/MAD, never mean/std). A creator whose recent yield
stays below LOW_YIELD_MAX steps down the same ladder.
"""

from __future__ import annotations

from datetime import datetime

from ._time import age_days, parse_ts

try:  # the app puts slices/ on sys.path: use the s03 baseline itself
    from s03_graph.baselines import rolling_baseline as _s03_rolling_baseline
except ImportError:  # slice tests run without slices/ on sys.path
    _s03_rolling_baseline = None

QUIET_DAYS = 7
DEMOTE_AFTER_DAYS = 14

# --- task 36: yield ------------------------------------------------------------
# Minimum history length before a yield verdict is trusted.
MIN_YIELD_UPLOADS = 5
# Most recent uploads judged against the rolling baseline. Judging the
# recent window against the LONGER rolling median is what makes low yield
# detectable: a creator whose last 7 uploads all land below their own
# 20-video median has collapsed form, even though they post daily.
YIELD_WINDOW = 7
# Below this share of recent uploads at/above the channel's own median,
# the creator is low-yield (e.g. 0/7 at/above median = 0.0).
LOW_YIELD_MAX = 0.25


def last_activity_at(node, activity: dict) -> datetime | None:
    """Last yield-bearing activity for a node: explicit record first, then
    the node's own last_seen_at."""
    stamp = activity.get(node.node_id) or node.last_seen_at
    return parse_ts(stamp)


def is_quiet(
    node, activity: dict, now: datetime, quiet_days: int = QUIET_DAYS
) -> bool:
    """True when the node has no yield-bearing activity in `quiet_days`."""
    last = last_activity_at(node, activity)
    if last is None:
        return False  # no evidence either way: do not judge
    age = age_days(last, now)
    return age is not None and age > quiet_days


def decay_quiet_creators(
    nodes,
    activity: dict,
    now: datetime,
    quiet_days: int = QUIET_DAYS,
    demote_after_days: int = DEMOTE_AFTER_DAYS,
) -> list[tuple[str, str, str]]:
    """Step quiet creators down. Returns [(node_id, old_state, new_state)].

    active + quiet > quiet_days        -> demoted
    demoted + quiet > demote_after_days -> cold
    Anything else (incl. probation/cold, or no activity evidence) is untouched.
    """
    out: list[tuple[str, str, str]] = []
    for node in nodes:
        last = last_activity_at(node, activity)
        if last is None:
            continue
        age = age_days(last, now)
        if age is None:
            continue
        if node.state == "active" and age > quiet_days:
            out.append((node.node_id, "active", "demoted"))
        elif node.state == "demoted" and age > demote_after_days:
            out.append((node.node_id, "demoted", "cold"))
    return out


def _rolling_median(view_counts: list[float]) -> float:
    """Rolling 20-video median via s03 baselines when importable, else the
    same median math locally (histories.py's median). Never mean/std."""
    if _s03_rolling_baseline is not None:
        return _s03_rolling_baseline(view_counts).median_views
    import statistics

    recent = list(view_counts)[-20:]
    return float(statistics.median(recent)) if recent else 0.0


def yield_ratio(view_counts: list[float]) -> float:
    """Share of the most recent uploads at/above the channel's own rolling
    20-video median (0.0 = every recent upload below median, 1.0 = all
    at/above). The baseline comes from the longer rolling window while
    the verdict covers only the recent window — that is what lets a
    daily below-median poster score 0.0. 0.0 when there are too few
    uploads to judge — callers treat that as "no yield evidence", never
    as low yield."""
    history = [float(v) for v in (view_counts or [])]
    if len(history) < MIN_YIELD_UPLOADS:
        return 0.0
    median_views = _rolling_median(history)
    if median_views <= 0:
        return 0.0
    recent = history[-YIELD_WINDOW:]
    at_or_above = sum(1 for v in recent if v >= median_views)
    return at_or_above / len(recent)


def is_low_yield(view_counts: list[float],
                 low_yield_max: float = LOW_YIELD_MAX) -> bool:
    """True when enough recent uploads exist AND the yield is below the
    floor. A daily poster whose every upload lands below their own median
    is low-yield even though they are never quiet."""
    recent = [float(v) for v in (view_counts or [])]
    if len(recent) < MIN_YIELD_UPLOADS:
        return False
    return yield_ratio(recent) < low_yield_max


def decay_low_yield_creators(
    nodes,
    view_histories: dict,
    low_yield_max: float = LOW_YIELD_MAX,
) -> list[tuple[str, str, str]]:
    """Step low-yield creators down the same ladder as quiet ones.

    `view_histories`: node_id -> list of recent view counts (most recent
    last; the rolling 20-video median is the yardstick). Returns
    [(node_id, old_state, new_state)].

    active + low yield   -> demoted
    demoted + low yield  -> cold
    Anything else (incl. probation/cold, or too few uploads to judge) is
    untouched — a thin history is never a verdict.
    """
    out: list[tuple[str, str, str]] = []
    for node in nodes:
        history = (view_histories or {}).get(node.node_id)
        if not is_low_yield(history, low_yield_max=low_yield_max):
            continue
        if node.state == "active":
            out.append((node.node_id, "active", "demoted"))
        elif node.state == "demoted":
            out.append((node.node_id, "demoted", "cold"))
    return out
