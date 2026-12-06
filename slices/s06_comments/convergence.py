"""Cross-platform convergence lock (SOP task 57).

A story locks when the same event surfaces INDEPENDENTLY on two or more
high-signal surfaces within 12 hours. Independence is the point: a
YouTube video and its own Instagram repost are one surface talking to
itself, not convergence. Two different creators / outlets / posts about
the same event on different platforms is convergence.

High-signal surfaces: youtube, instagram, x, facebook, news.
TikTok is deliberately NOT high-signal here (task 74: isolated
single-source TikTok noise is penalised unless corroborated) — a TikTok
event can join a lock only once another high-signal surface confirms it.
"""

from __future__ import annotations

import hashlib
from datetime import datetime

from .comment_models import ConvergenceLock, StoryEvent
from .privacy import check_public_source

HIGH_SIGNAL_PLATFORMS = frozenset({"youtube", "instagram", "x", "facebook", "news"})
DEFAULT_WINDOW_HOURS = 12
DEFAULT_MIN_SURFACES = 2


def _parse_ts(ts: str):
    try:
        return datetime.fromisoformat((ts or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _dispute_key(event: StoryEvent) -> str:
    return "+".join(sorted(e.lower() for e in (event.entities or [])))


def _independent(events) -> bool:
    """Independent = at least two distinct origins.

    Two events are independent when they have different source URLs AND
    different authors, or when one carries a different origin_url than
    the other (a re-upload / mirror of the same origin is NOT
    independent of its origin).
    """
    seen_urls = set()
    seen_authors = set()
    origins = set()
    for e in events:
        seen_urls.add((e.source_url or "").lower())
        seen_authors.add((e.creator_handle or "").lower())
        if e.origin_url:
            origins.add(e.origin_url.lower())
    if len(seen_urls) >= 2 and len(seen_authors) >= 2:
        return True
    if origins and len(origins) >= 2:
        return True
    if len(seen_urls) >= 2 and len(origins) == 0 and len(seen_authors) >= 2:
        return True
    return False


def check_convergence(events, *, window_hours: int = DEFAULT_WINDOW_HOURS,
                      min_surfaces: int = DEFAULT_MIN_SURFACES,
                      now: str = "") -> list[ConvergenceLock]:
    """Lock every event group that converges across surfaces in-window.

    Events are grouped by dispute key (shared entity set). Within a
    group, a lock forms when >= ``min_surfaces`` HIGH-signal surfaces
    each surface the event independently inside ``window_hours`` of the
    group's first sighting. TikTok events are carried in the group but
    never count toward the surface threshold on their own.
    """
    groups: dict[str, list[StoryEvent]] = {}
    for event in events or []:
        check_public_source(platform=event.platform,
                            source_url=event.source_url, source_kind="public")
        key = _dispute_key(event)
        if not key:
            continue
        groups.setdefault(key, []).append(event)
    locks = []
    for key, group in groups.items():
        group = sorted(group, key=lambda e: e.captured_at or "")
        first_ts = _parse_ts(group[0].captured_at)
        windowed = []
        for e in group:
            ts = _parse_ts(e.captured_at)
            if first_ts and ts and (ts - first_ts).total_seconds() > window_hours * 3600:
                continue
            windowed.append(e)
        high = [e for e in windowed if e.platform in HIGH_SIGNAL_PLATFORMS]
        surfaces = sorted({e.platform for e in high})
        lock_id = "lock-" + hashlib.sha256(
            (key + "|" + (group[0].captured_at or "")).encode()
        ).hexdigest()[:12]
        if len(surfaces) >= min_surfaces and _independent(high):
            locks.append(ConvergenceLock(
                lock_id=lock_id,
                dispute_key=key,
                surfaces=surfaces,
                first_seen_at=group[0].captured_at,
                locked_at=now or group[-1].captured_at,
                independent=True,
                blocked_reason="",
            ))
        else:
            reasons = []
            if len(surfaces) < min_surfaces:
                reasons.append(
                    f"only {len(surfaces)} high-signal surface(s) "
                    f"({', '.join(surfaces) or 'none'}) in {window_hours}h; "
                    f"need {min_surfaces}")
            if surfaces and not _independent(high):
                reasons.append("surfaces are not independent "
                               "(same URL/author/origin repost)")
            locks.append(ConvergenceLock(
                lock_id=lock_id,
                dispute_key=key,
                surfaces=surfaces,
                first_seen_at=group[0].captured_at,
                locked_at="",
                independent=False,
                blocked_reason="NO_CONVERGENCE: " + "; ".join(reasons),
            ))
    locks.sort(key=lambda l: l.first_seen_at or "")
    return locks
