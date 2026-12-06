"""Task 50 — Parasitic audience-overlap detection.

Detect when one creator's fanbase floods a rival's comment section,
signaling an active turf war or an unannounced callout. The signal is
two numbers: the share of B's commenters who also comment on A
(``overlap_ratio``) and the share of those shared authors' B-comments
carrying hostile markers (``hostile_ratio``).

Verdicts: ``turf_war`` (overlap >= 0.15 and hostile >= 0.30),
``watch`` (overlap >= 0.10), otherwise ``none``. Thresholds are
constants the operator can override per call — they are not hidden
magic. A single shared commenter never triggers anything: at least 3
shared authors are required.
"""

from __future__ import annotations

from .models import OverlapSignal
from .textutil import contains_phrase

HOSTILE_MARKERS = (
    "fake", "fraud", "scam", "exposed", "chor", "jhoot", "copy",
    "views k liye",
)

MIN_SHARED_AUTHORS = 3
WATCH_OVERLAP = 0.10
TURF_OVERLAP = 0.15
TURF_HOSTILE = 0.30


def _authors(comments: list[dict]) -> set[str]:
    return {str(c.get("author", "")).strip().lower() for c in comments if c.get("author")}


def detect_overlap(
    comments_a: list[dict],
    comments_b: list[dict],
    creator_a: str,
    creator_b: str,
    hostile_markers: tuple[str, ...] = HOSTILE_MARKERS,
    min_shared: int = MIN_SHARED_AUTHORS,
) -> OverlapSignal:
    """Measure A's fanbase flooding B's comment section.

    ``comments_a`` are comments on creator A's posts (A's fanbase),
    ``comments_b`` are comments on creator B's posts. Direction matters:
    call it once per direction to check both sides (task 54's two-way
    friction check lives in slice s06; this is the one-direction signal).
    """
    authors_a = _authors(comments_a)
    authors_b = _authors(comments_b)
    shared = sorted(authors_a & authors_b)
    overlap = round(len(shared) / len(authors_b), 3) if authors_b else 0.0

    hostile = 0
    shared_b_comments = [
        c for c in comments_b if str(c.get("author", "")).strip().lower() in set(shared)
    ]
    for comment in shared_b_comments:
        if any(contains_phrase(comment.get("text", ""), m) for m in hostile_markers):
            hostile += 1
    hostile_ratio = round(hostile / len(shared_b_comments), 3) if shared_b_comments else 0.0

    if len(shared) >= min_shared and overlap >= TURF_OVERLAP and hostile_ratio >= TURF_HOSTILE:
        verdict = "turf_war"
    elif len(shared) >= min_shared and overlap >= WATCH_OVERLAP:
        verdict = "watch"
    else:
        verdict = "none"

    return OverlapSignal(
        creator_a=creator_a,
        creator_b=creator_b,
        shared_commenters=shared,
        overlap_ratio=overlap,
        hostile_ratio=hostile_ratio,
        verdict=verdict,
    )


def both_directions(
    comments_a: list[dict],
    comments_b: list[dict],
    creator_a: str,
    creator_b: str,
    **kwargs,
) -> dict[str, OverlapSignal]:
    """Overlap signals for A-flooding-B and B-flooding-A together."""
    return {
        f"{creator_a}->{creator_b}": detect_overlap(
            comments_a, comments_b, creator_a, creator_b, **kwargs
        ),
        f"{creator_b}->{creator_a}": detect_overlap(
            comments_b, comments_a, creator_b, creator_a, **kwargs
        ),
    }
