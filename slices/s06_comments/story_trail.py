"""Living story trails (SOP task 56).

Chatter about the same dispute arrives scattered across YouTube,
Instagram, X, Facebook, TikTok, and TV. A trail merges those events
into one living, chronological record so a dispute is followed as one
story — not six disconnected feeds.

Merging rule: two events belong to the same trail when they share
entities (Jaccard >= ``min_entity_overlap`` over their entity sets, or
an identical dispute key) AND fall within ``time_window_hours`` of the
trail's latest event. Trails go "cold" after 48h without a new event
and revive if fresh chatter re-enters the window.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from .comment_models import StoryEvent, StoryTrail
from .privacy import check_public_source

DEFAULT_MIN_ENTITY_OVERLAP = 0.3
DEFAULT_TIME_WINDOW_HOURS = 72
COLD_AFTER_HOURS = 48


def _parse_ts(ts: str):
    try:
        return datetime.fromisoformat((ts or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _jaccard(a, b) -> float:
    sa, sb = set(a or []), set(b or [])
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def _trail_id(entities, first_seen_at: str) -> str:
    key = "|".join(sorted(e.lower() for e in entities)) + "|" + (first_seen_at or "")
    return "trail-" + hashlib.sha256(key.encode()).hexdigest()[:12]


def _dispute_key(entities) -> str:
    return "+".join(sorted(e.lower() for e in entities))


def new_trail(first_event: StoryEvent) -> StoryTrail:
    entities = list(first_event.entities or [])
    return StoryTrail(
        trail_id=_trail_id(entities, first_event.captured_at),
        dispute_key=_dispute_key(entities),
        entities=entities,
        events=[first_event],
        surfaces=[first_event.platform],
        earliest_receipt_at=first_event.captured_at,
        earliest_receipt_url=first_event.source_url,
        status="living",
        updated_at=first_event.captured_at,
    )


def add_event(trail: StoryTrail, event: StoryEvent) -> StoryTrail:
    """Append one event to a trail (privacy-gated) and refresh its state."""
    check_public_source(platform=event.platform, source_url=event.source_url,
                        source_kind="public")
    trail.events.append(event)
    trail.events.sort(key=lambda e: e.captured_at or "")
    for entity in event.entities or []:
        if entity not in trail.entities:
            trail.entities.append(entity)
    if event.platform not in trail.surfaces:
        trail.surfaces.append(event.platform)
    if event.captured_at and (not trail.earliest_receipt_at
                              or event.captured_at < trail.earliest_receipt_at):
        trail.earliest_receipt_at = event.captured_at
        trail.earliest_receipt_url = event.source_url
    if event.captured_at and (not trail.updated_at
                              or event.captured_at > trail.updated_at):
        trail.updated_at = event.captured_at
    trail.status = "living"
    return trail


def _belongs(event: StoryEvent, trail: StoryTrail, *,
             min_entity_overlap: float, time_window_hours: int) -> bool:
    if _dispute_key(event.entities or []) == trail.dispute_key:
        overlap = 1.0
    else:
        overlap = _jaccard(event.entities or [], trail.entities)
    if overlap < min_entity_overlap:
        return False
    event_ts = _parse_ts(event.captured_at)
    latest_ts = _parse_ts(trail.updated_at)
    if event_ts and latest_ts:
        if abs((event_ts - latest_ts).total_seconds()) > time_window_hours * 3600:
            return False
    return True


def merge_trails(events, *, min_entity_overlap: float = DEFAULT_MIN_ENTITY_OVERLAP,
                 time_window_hours: int = DEFAULT_TIME_WINDOW_HOURS,
                 now: str = "") -> list[StoryTrail]:
    """Merge a flat list of events into living story trails.

    Events are processed chronologically. Each event joins the best
    matching open trail (highest entity overlap) or starts a new one.
    Trails are marked "cold" when their latest event is older than
    48h before ``now`` (UTC now when ``now`` is empty).
    """
    ordered = sorted(events or [], key=lambda e: e.captured_at or "")
    trails: list[StoryTrail] = []
    for event in ordered:
        check_public_source(platform=event.platform,
                            source_url=event.source_url, source_kind="public")
        best, best_overlap = None, 0.0
        for trail in trails:
            if _belongs(event, trail, min_entity_overlap=min_entity_overlap,
                        time_window_hours=time_window_hours):
                overlap = _jaccard(event.entities or [], trail.entities)
                if overlap > best_overlap:
                    best, best_overlap = trail, overlap
        if best is None:
            trails.append(new_trail(event))
        else:
            add_event(best, event)
    now_ts = _parse_ts(now) if now else datetime.now(timezone.utc)
    for trail in trails:
        latest = _parse_ts(trail.updated_at)
        if latest and now_ts and (now_ts - latest).total_seconds() > COLD_AFTER_HOURS * 3600:
            trail.status = "cold"
    trails.sort(key=lambda t: t.updated_at or "", reverse=True)
    return trails
