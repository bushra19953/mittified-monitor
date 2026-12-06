"""Task 49 — Comment-section spike detection for accusation phrases.

Scan comment sections for sudden spikes in shared accusation phrases
("views k liye", "suboot", "fake", rival handles) that expose hidden beef
before any creator responds. A spike is a rate jump against a baseline
window, not a raw count: ``current_rate / baseline_rate >= min_ratio``
with at least ``min_current`` matching comments in the current window.

Comments are plain dicts: ``{"author", "text", "at", "section_url",
"platform"}`` — the shape collectors emit (task 14 snapshots). Rival
handles are passed in by the caller (the graph owns them); the default
phrase list is the SOP's own set plus near-synonyms, overridable.
"""

from __future__ import annotations

from .models import CommentSpike
from .textutil import contains_phrase

ACCUSATION_PHRASES = (
    "views k liye",
    "suboot",
    "fake",
    "scripted",
    "proof",
    "jhoot",
    "drama",
)


def _phrase_rate(comments: list[dict], phrase: str) -> tuple[int, float]:
    count = sum(1 for c in comments if contains_phrase(c.get("text", ""), phrase))
    rate = count / len(comments) if comments else 0.0
    return count, rate


def detect_spikes(
    current_comments: list[dict],
    baseline_comments: list[dict],
    phrases: tuple[str, ...] = ACCUSATION_PHRASES,
    rival_handles: tuple[str, ...] = (),
    min_ratio: float = 3.0,
    min_current: int = 3,
    window_start: str = "",
    window_end: str = "",
) -> list[CommentSpike]:
    """Detect accusation-phrase spikes in one comment section.

    Rival handles are treated as phrases too (a handle flooding the
    section is itself a signal). A phrase with a zero baseline rate spikes
    only when its current count reaches ``min_current`` — a single stray
    comment is never a spike. Results are sorted by ratio, highest first.
    """
    all_phrases = list(phrases) + [h for h in rival_handles if h]
    platform = current_comments[0].get("platform", "") if current_comments else ""
    section = current_comments[0].get("section_url", "") if current_comments else ""
    spikes: list[CommentSpike] = []
    for phrase in all_phrases:
        cur_count, cur_rate = _phrase_rate(current_comments, phrase)
        if cur_count < min_current:
            continue
        base_count, base_rate = _phrase_rate(baseline_comments, phrase)
        if base_rate <= 0:
            # No baseline presence at all: a genuine emergence, not a ratio.
            ratio = float(cur_count)
        else:
            ratio = cur_rate / base_rate
        if ratio < min_ratio:
            continue
        spikes.append(
            CommentSpike(
                phrase=phrase,
                platform=platform,
                section_url=section,
                baseline_rate=round(base_rate, 4),
                current_rate=round(cur_rate, 4),
                ratio=round(ratio, 2),
                current_count=cur_count,
                window_start=window_start,
                window_end=window_end,
            )
        )
    spikes.sort(key=lambda s: s.ratio, reverse=True)
    return spikes


def scan_sections(
    comments_by_section: dict[str, list[dict]],
    baseline_by_section: dict[str, list[dict]],
    **kwargs,
) -> dict[str, list[CommentSpike]]:
    """Run :func:`detect_spikes` per comment section (one URL = one section)."""
    return {
        section: detect_spikes(comments, baseline_by_section.get(section, []), **kwargs)
        for section, comments in comments_by_section.items()
    }
