"""Task 91 — Priority badges for stories breaking across 2+ core surfaces.

A lead's ``platforms`` list (core Lead) names the surfaces where the story
has surfaced. A story breaking on two or more core surfaces gets a priority
badge for instant escalation. No network access; pure function of the Lead.
"""

from __future__ import annotations

from mittified_monitor.core.models import Lead

# Core surfaces per the SOP (YouTube, Instagram, X, Facebook, TikTok, News).
CORE_SURFACES = {"youtube", "instagram", "x", "facebook", "tiktok", "news"}

BADGE_MIN_SURFACES = 2
BADGE_TWO = "PRIORITY"
BADGE_MULTI = "PRIORITY · MULTI-SURFACE"


def core_surfaces(lead: Lead) -> set[str]:
    """Core surfaces this lead has broken on (normalised, core only)."""
    found = set()
    for p in lead.platforms or []:
        name = str(p).strip().lower()
        if name in CORE_SURFACES:
            found.add(name)
    return found


def badge_level(lead: Lead) -> int:
    """0 = no badge, 1 = two surfaces, 2 = three or more surfaces."""
    n = len(core_surfaces(lead))
    if n >= 3:
        return 2
    if n >= BADGE_MIN_SURFACES:
        return 1
    return 0


def priority_badge(lead: Lead) -> str:
    """The badge string for a lead, or "" when it earns none (task 91)."""
    level = badge_level(lead)
    if level == 2:
        return BADGE_MULTI
    if level == 1:
        return BADGE_TWO
    return ""


def annotate(lead: Lead) -> dict:
    """Lead as a dict plus its badge fields (for the triage UI / shortlist)."""
    from mittified_monitor.core.models import to_dict

    d = to_dict(lead)
    d["core_surfaces"] = sorted(core_surfaces(lead))
    d["badge_level"] = badge_level(lead)
    d["badge"] = priority_badge(lead)
    return d


# --- Task 82: Breakout Flash alert (deep layer) -------------------------------
# At most 1 Flash alert/day, only when a spike clears >= 3x velocity in
# <= 2h across two surfaces. The velocity here is MENTION velocity
# (s03): mentions in the last 2h vs the entity's baseline mentions/hour.
# A first sighting (baseline 0) can never trigger — an unmeasured spike
# is not a 3x spike.

FLASH_RATIO = 3.0
FLASH_WINDOW_HOURS = 2.0
FLASH_MIN_SURFACES = 2


def badge_for_surfaces(surfaces) -> str:
    """Priority badge for a correlated story's surface set (task 91).

    Same rule as ``priority_badge`` but over a plain surface collection
    (a correlated story is not a Lead yet — it has surfaces, not a
    lead_id). Podcasts are not a core surface per the SOP list, so a
    youtube+podcasts story earns no badge; youtube+news does.
    """
    found = {str(s).strip().lower() for s in (surfaces or [])} & CORE_SURFACES
    if len(found) >= 3:
        return BADGE_MULTI
    if len(found) >= BADGE_MIN_SURFACES:
        return BADGE_TWO
    return ""


def flash_alert(recent_2h_mentions: int, baseline_per_hour: float,
                surface_count: int) -> dict:
    """Task 82 flash-alert check: >= 3x velocity in <= 2h, 2+ surfaces.

    ``recent_2h_mentions`` is the entity's mention count in the last 2
    hours; ``baseline_per_hour`` is its baseline mention rate per hour
    (median active-day rate / 24, from s03). Returns a dict with the
    measured ratio and whether the alert triggers. Baseline 0 (first
    sighting) or a single surface never triggers, however many mentions.
    A baseline so thin that fewer than 1 mention is expected in 2h also
    never triggers: a single mention against an expectation of 0.08 is
    a 12x "flash" made of one packet, which is noise, not a breakout.
    """
    if surface_count < FLASH_MIN_SURFACES or baseline_per_hour <= 0:
        return {"triggered": False, "ratio": None,
                "reason": "needs 2+ surfaces and a measured baseline"}
    expected = baseline_per_hour * FLASH_WINDOW_HOURS
    if expected < 1.0:
        return {"triggered": False, "ratio": None,
                "expected_2h_mentions": round(expected, 3),
                "reason": "baseline too thin for a 2h flash check "
                          "(< 1 mention expected)"}
    ratio = recent_2h_mentions / expected if expected > 0 else 0.0
    triggered = ratio >= FLASH_RATIO
    return {
        "triggered": triggered,
        "ratio": round(ratio, 3),
        "recent_2h_mentions": recent_2h_mentions,
        "expected_2h_mentions": round(expected, 3),
        "surface_count": surface_count,
        "reason": "flash: >=3x velocity in <=2h across 2+ surfaces"
                  if triggered else "below flash threshold",
    }
