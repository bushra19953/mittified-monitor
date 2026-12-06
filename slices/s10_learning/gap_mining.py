"""Task 96 — Khabri 2.0 upload-gap + dormant Khabri YT comment mining.

Captures orphaned community demand before Khabri 2.0 pivots: videos with
no follow-up inside the gap window, and viewer comments on the dormant
Khabri YT channel asking for a part 2 / coverage / return.

This module consumes RECORDED video lists and comment samples only (fixtures
or s06/s08 output). It never fetches comments or videos itself, and it
never calls any AI API: the <= 5-item batches it builds are exported for
Gemini Web, which is human-side (task 78).
"""

from __future__ import annotations

from dataclasses import dataclass, field

GEMINI_BATCH_MAX = 5
GAP_WINDOW_DAYS = 14

# Comment phrases that signal orphaned demand (English + Roman-Urdu).
# "song name" is grounded in the recorded Khabri 2.0 comment sample
# (2026-12-06 store: 5 of 200 YouTube comments on Khabri videos ask
# for the song name — "song name?", "outro song name?", "last song
# name?" — an unanswered question the channel never follows up).
ORPHANED_PHRASES = (
    "part 2", "part two", "where is", "why no video", "please cover",
    "when will", "waiting for", "next video", "kab ayega", "kab aayega",
    "video kab", "please make", "cover this", "miss your videos",
    "song name",
)


@dataclass
class GapVideo:
    """A recorded competitor video (slice-local)."""
    video_id: str
    channel: str  # "Khabri 2.0" | "Khabri YT"
    title: str
    uploaded_at: str  # ISO-8601
    views: int = 0
    has_follow_up: bool = False
    comment_sample: list = field(default_factory=list)  # recorded strings


def orphaned_demand(comments) -> list[dict]:
    """Comments whose text asks for more coverage (heuristic, recorded text)."""
    hits = []
    for text in comments or []:
        lowered = str(text).lower()
        for phrase in ORPHANED_PHRASES:
            if phrase in lowered:
                hits.append({"comment": str(text), "phrase": phrase})
                break
    return hits


def upload_gaps(videos, gap_days: int = GAP_WINDOW_DAYS) -> list[GapVideo]:
    """Videos with no follow-up inside the gap window (orphaned topics).

    A video is a gap when Khabri never followed it up; the gap window is
    only used to rank gaps by age in the batch, not to invent uploads.
    """
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    gaps = []
    for v in videos or []:
        if v.has_follow_up:
            continue
        try:
            age_days = (now - datetime.fromisoformat(v.uploaded_at)).days
        except ValueError:
            age_days = 0
        if age_days >= gap_days:
            gaps.append(v)
    return gaps


def build_gemini_batch(items, batch_size: int = GEMINI_BATCH_MAX) -> list[dict]:
    """Chunk items into <= 5-item batches for Gemini Web (task 78).

    Each batch is a plain dict ready to paste/export; nothing is sent
    anywhere by this code.
    """
    if batch_size < 1 or batch_size > GEMINI_BATCH_MAX:
        raise ValueError(f"batch_size must be 1..{GEMINI_BATCH_MAX}")
    batches = []
    for i in range(0, len(items), batch_size):
        chunk = items[i:i + batch_size]
        batches.append({
            "batch_id": f"gap-{i // batch_size + 1}",
            "instruction": (
                "For Gemini Web: mine these recorded Khabri 2.0 / Khabri YT "
                "items for orphaned community demand: unanswered questions, "
                "part-2 requests, and topics Khabri never followed up. "
                "Return the demand angle per item, nothing else."
            ),
            "items": chunk,
        })
    return batches
