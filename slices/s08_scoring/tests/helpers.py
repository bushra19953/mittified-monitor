"""Shared fictional fixtures for s08 tests. No real handles or data."""

from mittified_monitor.core.models import AssetPacket


def packet(
    pid,
    handle="creator_alpha",
    platform="youtube",
    kind="post",
    text="",
    url="",
    metrics=None,
    at="2026-12-01T10:00:00+00:00",
):
    return AssetPacket(
        packet_id=pid,
        source_url=url,
        captured_at=at,
        creator_handle=handle,
        platform=platform,
        kind=kind,
        text=text,
        metrics=dict(metrics or {}),
    )


def clip(pid, handle="creator_alpha", url="https://example.invalid/clip1", at="2026-12-01T10:00:00+00:00", text=""):
    return packet(pid, handle=handle, platform="youtube", kind="clip", text=text, url=url, at=at)


def reel(pid, handle="creator_alpha", url="https://example.invalid/reel1", at="2026-12-01T10:00:00+00:00", text=""):
    """Short-form video receipt (FIX 1): a reel counts exactly like a clip."""
    return packet(pid, handle=handle, platform="facebook", kind="reel", text=text, url=url, at=at)


def podcast(pid, handle="creator_alpha", url="https://example.invalid/ep1", at="2026-12-01T10:00:00+00:00", text=""):
    """Audio receipt (FIX 1 B1): a podcast episode with a URL counts
    exactly like a clip — the s07 task-70 audio receipt."""
    return packet(pid, handle=handle, platform="podcasts", kind="podcast", text=text, url=url, at=at)


def rumor_post(pid, handle="creator_alpha", at="2026-12-01T10:00:00+00:00", text="heard something happened"):
    return packet(pid, handle=handle, platform="x", kind="post", text=text, at=at)
