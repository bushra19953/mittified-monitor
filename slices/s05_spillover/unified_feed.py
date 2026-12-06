"""Task 41 — Unified feed.

Pull YouTube, Instagram, X, Facebook, TikTok and regional news alerts into
one time-ordered stream so the operator never logs into six apps daily.

Surface independence (task 6, honoured here): a surface that errors is
reported in ``failed_surfaces`` and never stalls the remaining surfaces.
Dedup is by exact ``source_url`` — the first (earliest-captured) copy wins.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from mittified_monitor.core.models import AssetPacket

from .textutil import parse_ts

SURFACES = ("youtube", "instagram", "x", "facebook", "tiktok", "news")


@dataclass
class SurfaceError:
    """A per-surface collection failure. Carried, never raised into the feed."""

    platform: str
    reason: str  # e.g. "rate_limit", "captcha", "blank_response", "layout_break"


@dataclass
class UnifiedFeedResult:
    items: list = field(default_factory=list)  # AssetPacket, newest first
    per_surface_counts: dict = field(default_factory=dict)
    failed_surfaces: list = field(default_factory=list)  # SurfaceError
    duplicates_dropped: int = 0


def merge_feed(
    sources: dict[str, list[AssetPacket] | SurfaceError],
) -> UnifiedFeedResult:
    """Merge per-surface packet lists into one deduped, newest-first feed.

    ``sources`` maps platform -> packet list, or a :class:`SurfaceError` when
    that surface failed this sweep. Unknown platform keys are kept (the feed
    must not silently drop a new surface); only the six known surfaces are
    pre-seeded with a zero count.
    """
    items: list[AssetPacket] = []
    seen_urls: set[str] = set()
    counts = {surface: 0 for surface in SURFACES}
    failed: list[SurfaceError] = []
    duplicates = 0

    for platform, payload in sources.items():
        if isinstance(payload, SurfaceError):
            failed.append(payload)
            counts.setdefault(platform, 0)
            continue
        counts.setdefault(platform, 0)
        for packet in payload:
            counts[platform] += 1
            if packet.source_url in seen_urls:
                duplicates += 1
                continue
            seen_urls.add(packet.source_url)
            items.append(packet)

    items.sort(key=lambda p: parse_ts(p.captured_at), reverse=True)
    return UnifiedFeedResult(
        items=items,
        per_surface_counts=counts,
        failed_surfaces=failed,
        duplicates_dropped=duplicates,
    )


def feed_coverage(result: UnifiedFeedResult) -> dict:
    """One-line health summary: live surfaces vs failed vs empty."""
    live = [s for s, c in result.per_surface_counts.items() if c > 0]
    empty = [s for s, c in result.per_surface_counts.items() if c == 0]
    return {
        "total_items": len(result.items),
        "live_surfaces": sorted(live),
        "empty_surfaces": sorted(empty),
        "failed_surfaces": sorted(e.platform for e in result.failed_surfaces),
        "duplicates_dropped": result.duplicates_dropped,
    }
