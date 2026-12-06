"""Task 31 — discovery health by entity turnover, not raw post volume.

If the same 10-20 handles dominate seven straight days, the discovery net is
stale and search terms widen automatically to adjacent sub-niches. This module
produces the widened term list and the health report; applying the widened
terms to live collectors is the sweep slice's job (s01/s02) — the list is the
contract between the two.
"""

from __future__ import annotations

from .models import DiscoveryHealth

DOMINANCE_DAYS = 7
DOMINANCE_TOP_N = 20
DOMINANCE_MIN_SHARED = 10
HEALTHY_TURNOVER_FLOOR = 0.15

# Adjacent sub-niches to widen into when discovery is dominated by stale
# loops. Terms are plain text so Zubair can edit them without touching code.
ADJACENT_NICHES: dict[str, list[str]] = {
    "esports": ["pmgc", "pubg mobile esports", "esports tournament"],
    "rap": ["rap battle", "diss track", "hip hop pakistan"],
    "podcasts": ["podcast clip", "podcast controversy", "talk show clip"],
    "civic": ["fir", "court notice", "police case"],
    "gaming": ["gaming drama", "streamer feud"],
    "music": ["music video controversy", "singer feud"],
    "lifestyle": ["vlogger drama", "lifestyle controversy"],
    "local_news": ["breaking news pakistan", "local news scandal"],
}


def jaccard_turnover(before, after) -> float:
    """1 - Jaccard similarity: 0.0 = identical roster, 1.0 = total churn.

    Two empty sets count as no turnover (0.0), not total churn.
    Each side may be a set or an ordered list of handles (best first);
    lists are converted to sets before the union/intersection.
    """
    before = set(before)
    after = set(after)
    union = before | after
    if not union:
        return 0.0
    return 1.0 - len(before & after) / len(union)


def turnover_over_window(daily_sets: list[set]) -> float:
    """Turnover between the first and last day of the window."""
    if len(daily_sets) < 2:
        return 0.0
    return jaccard_turnover(daily_sets[0], daily_sets[-1])


def dominant_handles(
    daily_sets: list,
    days: int = DOMINANCE_DAYS,
    top_n: int = DOMINANCE_TOP_N,
    min_shared: int = DOMINANCE_MIN_SHARED,
) -> tuple[bool, list]:
    """True when the same >=min_shared handles sit in the top-N every day.

    Each day may be an ordered list (best first, sliced to top_n) or a plain
    set (used whole). Returns (dominated, shared_handles_sorted).
    """
    window = daily_sets[-days:] if len(daily_sets) >= days else daily_sets
    if len(window) < days:
        return False, []
    tops: list[set] = []
    for day in window:
        if isinstance(day, (list, tuple)):
            tops.append(set(day[:top_n]))
        else:
            tops.append(set(day))
    shared = set.intersection(*tops) if tops else set()
    return len(shared) >= min_shared, sorted(shared)


def widen_search_terms(
    base_terms: list[str],
    niches: list[str] | None = None,
    adjacent: dict[str, list[str]] | None = None,
) -> list[str]:
    """Base terms plus adjacent-niche terms, de-duplicated case-insensitively.

    `niches` selects which adjacent niches to widen into; None widens into
    all of them. Base order is preserved, new terms appended in niche order.
    """
    table = adjacent if adjacent is not None else ADJACENT_NICHES
    wanted = list(table) if niches is None else [n for n in niches if n in table]
    seen = {t.strip().lower() for t in base_terms}
    out = list(base_terms)
    for niche in wanted:
        for term in table[niche]:
            if term.strip().lower() not in seen:
                seen.add(term.strip().lower())
                out.append(term)
    return out


def publish_widened_terms(config_path: str, widened_terms: list[str]) -> list[str]:
    """Task 31 (application half): write the widened search terms into the
    sweep's live config file so the next sweep's searches actually use
    them.

    Uses the s02 config file API (`load_config` / `save_config`) at
    runtime — the shipped DEFAULTS in config.py are untouched; the
    `[search]` section is created in the operator's config.ini only.
    Existing operator terms are kept first, widened terms appended
    de-duplicated (case-insensitive). Returns the full term list now in
    the file. Raises RuntimeError when the config API cannot be imported
    (loud, never a silent no-op).
    """
    try:
        from s02_sweep.config import cfg_list, load_config, save_config
    except ImportError:
        try:
            from config import cfg_list, load_config, save_config
        except ImportError as exc:
            raise RuntimeError(
                "s02_sweep.config API unavailable; cannot publish "
                "widened search terms") from exc
    cfg = load_config(config_path)
    if not cfg.has_section("search"):
        cfg.add_section("search")
    current = cfg_list(cfg, "search", "terms")
    seen = {t.strip().lower() for t in current}
    merged = list(current)
    for term in widened_terms:
        if term.strip().lower() not in seen:
            seen.add(term.strip().lower())
            merged.append(term)
    cfg.set("search", "terms", ", ".join(merged))
    save_config(cfg, config_path)
    return merged


def assess_discovery_health(
    daily_sets: list,
    base_terms: list[str],
    window_days: int = DOMINANCE_DAYS,
    niches: list[str] | None = None,
) -> DiscoveryHealth:
    """Full task-31 report for one window of daily active-handle sets."""
    turnover = turnover_over_window(daily_sets)
    dominated, shared = dominant_handles(daily_sets, days=window_days)
    widened: list[str] = []
    if dominated:
        widened = widen_search_terms(base_terms, niches=niches)
    if dominated:
        recommendation = (
            f"Discovery dominated by {len(shared)} handles for {window_days} "
            f"straight days; widened search into adjacent niches "
            f"({len(widened) - len(base_terms)} new terms)."
        )
    elif turnover < HEALTHY_TURNOVER_FLOOR:
        recommendation = (
            f"Turnover {turnover:.2f} is below the healthy floor "
            f"{HEALTHY_TURNOVER_FLOOR}; consider widening search terms."
        )
    else:
        recommendation = f"Discovery healthy: turnover {turnover:.2f}."
    return DiscoveryHealth(
        window_days=window_days,
        turnover=round(turnover, 4),
        dominated=dominated,
        dominant_handles=shared,
        widened_terms=widened,
        recommendation=recommendation,
    )
