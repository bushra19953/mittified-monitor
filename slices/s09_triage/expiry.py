"""48-hour auto-expiry — SOP task 90.

Unpicked leads expire after 48 hours of flat engagement unless a fresh
twist revives them, keeping the queue fast and ruthless. Expiry is
DERIVED, never stored: the queue builder recomputes it on every build,
so a lead that gets a fresh twist is back in the queue without any
un-expiry bookkeeping.

Definitions (pure functions, no I/O):
- "flat": no captured packet overlapping the lead's entities in the last
  48 hours. Packets are the only engagement evidence this slice can see;
  view-count deltas live in the s03 velocity feed, not here.
- "fresh twist": any overlapping packet captured inside the window.
- A lead with an unknown ``created_at`` is NEVER expired — missing data
  must not silently kill a lead.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from mittified_monitor.core.models import AssetPacket, Lead

FLAT_HOURS = 48


def parse_ts(value: str) -> datetime | None:
    """Parse an ISO-8601 timestamp; tolerate a trailing ``Z`` and junk."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def packet_overlaps_lead(packet: AssetPacket, lead: Lead) -> bool:
    """True when a packet belongs to a lead's story.

    Match on the packet's creator handle being one of the lead's
    entities, or any entity name appearing in the packet text
    (case-insensitive). Matching is deliberately broad: expiry must
    err toward keeping a lead alive.
    """
    entities = [str(e) for e in (lead.entities or [])]
    if not entities:
        return False
    handle = (packet.creator_handle or "").strip()
    if handle and handle in entities:
        return True
    text = (packet.text or "").casefold()
    return any(ent.casefold() in text for ent in entities if ent)


def has_fresh_twist(
    lead: Lead,
    packets: list[AssetPacket],
    now: datetime,
    flat_hours: int = FLAT_HOURS,
) -> bool:
    """True when an overlapping packet was captured inside the window."""
    cutoff = now - timedelta(hours=flat_hours)
    for packet in packets:
        captured = parse_ts(packet.captured_at)
        if captured is None or captured < cutoff:
            continue
        if packet_overlaps_lead(packet, lead):
            return True
    return False


def is_expired(
    lead: Lead,
    packets: list[AssetPacket],
    decided_ids: set[str],
    now: datetime,
    flat_hours: int = FLAT_HOURS,
) -> bool:
    """True when a lead should drop out of the morning queue.

    Decided leads are not "expired" (they are done, and the queue
    excludes them for a different reason). Unknown age never expires.
    """
    if lead.lead_id in decided_ids:
        return False
    created = parse_ts(lead.created_at)
    if created is None:
        return False
    if now - created <= timedelta(hours=flat_hours):
        return False
    return not has_fresh_twist(lead, packets, now, flat_hours)


def expired_leads(
    leads: list[Lead],
    packets: list[AssetPacket],
    decided_ids: set[str],
    now: datetime,
    flat_hours: int = FLAT_HOURS,
) -> list[str]:
    """Lead ids that expired under the 48-hour flat rule."""
    return [
        lead.lead_id
        for lead in leads
        if is_expired(lead, packets, decided_ids, now, flat_hours)
    ]
