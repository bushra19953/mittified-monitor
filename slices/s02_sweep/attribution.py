"""Task 17 — attribution tagging on every captured asset packet.

Every packet must carry its exact source URL, capture timestamp, and
original creator handle (SOP task 17). Tagging is enforced at the sweep
boundary: :func:`tag_packet` fills a missing timestamp, validates the
other two fields, and — on failure — marks the packet
``blocked_reason="missing_attribution: ..."`` instead of dropping it
silently. The sweep runner refuses blocked packets, so a packet without
attribution can never reach the feed or the triage queue.
"""

from __future__ import annotations

from urllib.parse import urlparse

from mittified_monitor.core.models import AssetPacket, utcnow


def attribution_complete(packet: AssetPacket) -> bool:
    """True when all three attribution fields are present and usable."""
    if not packet.source_url or urlparse(packet.source_url).scheme not in (
        "http",
        "https",
    ):
        return False
    if not packet.captured_at:
        return False
    if not packet.creator_handle or not packet.creator_handle.strip():
        return False
    return True


def tag_packet(packet: AssetPacket, now: str | None = None) -> AssetPacket:
    """Stamp and validate attribution on ``packet`` (mutates in place).

    Fills ``captured_at`` when empty. On any failure the packet keeps its
    data but gains ``blocked_reason`` so downstream stages must refuse it.
    """
    if not packet.captured_at:
        packet.captured_at = now or utcnow()
    problems = []
    if not packet.source_url:
        problems.append("source_url empty")
    elif urlparse(packet.source_url).scheme not in ("http", "https"):
        problems.append(f"source_url not http(s): {packet.source_url!r}")
    if not packet.creator_handle or not packet.creator_handle.strip():
        problems.append("creator_handle empty")
    if not packet.captured_at:
        problems.append("captured_at empty")
    if problems:
        packet.blocked_reason = "missing_attribution: " + "; ".join(problems)
    else:
        packet.blocked_reason = ""
    return packet


def require_attribution(packet: AssetPacket) -> AssetPacket:
    """Tag and raise ``ValueError`` when attribution is incomplete.

    Use at strict entry points where a blocked packet must not continue.
    """
    tag_packet(packet)
    if packet.blocked_reason:
        raise ValueError(packet.blocked_reason)
    return packet
