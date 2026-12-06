"""Task 38 — rank rising creators by sudden view-to-subscriber surges during
a live clash, not by legacy channels with dead subscriber counts.

A 15k-subscriber creator hitting 120k views (surge 8.0) outranks a stale
mega-channel whose big subscriber base produces flat views. Ranking is by
views/subscriber, tie-broken by views against the channel's own rolling
baseline, so a dead-sub legacy channel can never win on size alone.
"""

from __future__ import annotations


def surge_ratio(views: float, subscribers: int) -> float:
    """Views per subscriber. Zero subscribers -> views alone (ratio = views)."""
    if subscribers <= 0:
        return float(views)
    return views / subscribers


def baseline_multiple(views: float, baseline_median_views: float) -> float:
    """Views as a multiple of the channel's own rolling baseline."""
    if baseline_median_views <= 0:
        return float(views)
    return views / baseline_median_views


def rank_clash_risers(rows: list[dict]) -> list[dict]:
    """Rank creators surging during a live clash.

    Each row: {"node_id"/"handle", "views", "subscribers",
    "baseline_median_views", "in_clash"}. Only rows with in_clash True are
    ranked. Sort key: (surge_ratio desc, baseline_multiple desc, views desc).
    Returns new dicts with "surge_ratio", "baseline_multiple" and "rank"
    attached; input rows are untouched.
    """
    ranked = []
    for row in rows:
        if not row.get("in_clash"):
            continue
        views = float(row.get("views", 0) or 0)
        subs = int(row.get("subscribers", 0) or 0)
        baseline = float(row.get("baseline_median_views", 0) or 0)
        ranked.append(
            {
                **row,
                "surge_ratio": round(surge_ratio(views, subs), 4),
                "baseline_multiple": round(baseline_multiple(views, baseline), 4),
            }
        )
    ranked.sort(
        key=lambda r: (
            -r["surge_ratio"],
            -r["baseline_multiple"],
            -float(r.get("views", 0) or 0),
        )
    )
    for i, row in enumerate(ranked, start=1):
        row["rank"] = i
    return ranked
