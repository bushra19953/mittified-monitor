"""Comment-skepticism weighting against raw view spikes (SOP task 68).

High views paired with dominant audience pushback ("fake", "scripted",
"prank", "staged") signal manufactured bait, not a genuine eruption.
This module weighs the skepticism share of a comment sample against the
view count and returns a down-weight factor plus a manufactured-bait flag.

It reads only comment text already captured by the sweep (public comments,
task 49). It never fetches anything itself.
"""

from __future__ import annotations

from dataclasses import dataclass

from .normalize import normalize_text

# Normalized phrases that mark a comment as skeptical pushback.
SKEPTICISM_PHRASES = (
    "fake",
    "scripted",
    "prank",
    "staged",
    "acting",
    "drama",
    "paid",
    "clickbait",
    "jhuta",  # both Roman spellings of "jhoota" (liar); listed, not folded
    "jhoota",
    "natak",
)

# Normalized phrases that mark a comment as demanding proof (doubt, but
# counted separately — a proof demand is also the Khabri gap signal).
PROOF_DEMAND_PHRASES = (
    "suboot",
    "proof",
    "full clip",
    "pura clip",
    "sabot",
)

DEFAULT_SKEPTICISM_THRESHOLD = 0.5  # dominant pushback = >= half the sample
DEFAULT_SPIKE_VIEWS = 100_000  # a "view spike" needs a big absolute number


@dataclass
class SkepticismReport:
    total_comments: int
    skepticism_share: float  # fraction of comments carrying pushback phrases
    proof_demand_share: float  # fraction demanding proof / full clip
    weight: float  # score multiplier: 1 - skepticism_share, floor 0.10
    manufactured_bait: bool  # view spike AND dominant skepticism
    views: int = 0


def _contains_any(text: str, phrases: tuple[str, ...]) -> bool:
    return any(p in text for p in phrases)


def analyze_comments(
    comments: list[str],
    views: int,
    skepticism_threshold: float = DEFAULT_SKEPTICISM_THRESHOLD,
    spike_views: int = DEFAULT_SPIKE_VIEWS,
) -> SkepticismReport:
    """Weigh one comment sample against its view count (task 68)."""
    total = len(comments)
    if total == 0:
        return SkepticismReport(
            total_comments=0,
            skepticism_share=0.0,
            proof_demand_share=0.0,
            weight=1.0,
            manufactured_bait=False,
            views=views,
        )
    skeptical = 0
    proof_demands = 0
    for comment in comments:
        norm = normalize_text(comment)
        if _contains_any(norm, SKEPTICISM_PHRASES):
            skeptical += 1
        if _contains_any(norm, PROOF_DEMAND_PHRASES):
            proof_demands += 1
    skepticism_share = skeptical / total
    proof_demand_share = proof_demands / total
    weight = max(0.10, 1.0 - skepticism_share)
    manufactured_bait = views >= spike_views and skepticism_share >= skepticism_threshold
    return SkepticismReport(
        total_comments=total,
        skepticism_share=skepticism_share,
        proof_demand_share=proof_demand_share,
        weight=weight,
        manufactured_bait=manufactured_bait,
        views=views,
    )


def apply_skepticism(score: float, report: SkepticismReport) -> tuple[float, SkepticismReport]:
    """Down-weight a lead score by the comment skepticism of its thread."""
    return score * report.weight, report
