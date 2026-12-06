"""Task 44 — Cross-habitat spillover detection.

Detect the moment an incident jumps from TikTok or a small podcast onto
YouTube, Instagram, or News/FIR surfaces. An incident is a packet group
sharing an entity signature; it is a spillover when the group spans at
least ``min_surfaces`` distinct surfaces inside ``window_hours`` of the
first packet. The origin surface is where the earliest packet appeared —
that is the surface the system must learn breaks leads first (task 45).

Entity signatures come from the canonical roster (slice s03). Without a
roster, packets cannot be grouped into incidents at all and the function
returns no events — guessing incidents from bare keywords would flood the
feed, so the refusal is explicit, not silent.
"""

from __future__ import annotations

import hashlib

from mittified_monitor.core.models import AssetPacket

from .models import SpilloverEvent
from .textutil import hours_between, normalize_text, parse_ts


def _signature(packet: AssetPacket, roster: list[str]) -> tuple[str, ...]:
    n_text = normalize_text(packet.text)
    return tuple(sorted({e for e in roster if normalize_text(e) in n_text}))


def _event_id(signature: tuple[str, ...], first_at: str) -> str:
    digest = hashlib.sha256(
        ("|".join(signature) + "@" + first_at).encode("utf-8")
    ).hexdigest()[:12]
    return f"spill-{digest}"


def detect_spillover(
    packets: list[AssetPacket],
    entity_roster: list[str],
    window_hours: float = 12.0,
    min_surfaces: int = 2,
) -> list[SpilloverEvent]:
    """Group packets into incidents and return the ones that spilled over.

    Only packets matching at least one roster entity take part. Groups are
    split when a later packet lands more than ``window_hours`` after the
    group's first packet (a new flare-up is a new incident, not the old one
    dragging on). Events are returned earliest-first.
    """
    if not entity_roster:
        return []
    groups: dict[tuple[str, ...], list[AssetPacket]] = {}
    for packet in sorted(packets, key=lambda p: parse_ts(p.captured_at)):
        sig = _signature(packet, entity_roster)
        if not sig:
            continue
        groups.setdefault(sig, []).append(packet)

    events: list[SpilloverEvent] = []
    for sig, group in groups.items():
        # Split the group into window-bounded bursts.
        bursts: list[list[AssetPacket]] = []
        for packet in group:
            if bursts and hours_between(bursts[-1][0].captured_at, packet.captured_at) <= window_hours:
                bursts[-1].append(packet)
            else:
                bursts.append([packet])
        for burst in bursts:
            surfaces: dict[str, str] = {}
            for packet in burst:
                surfaces.setdefault(packet.platform, packet.captured_at)
            if len(surfaces) < min_surfaces:
                continue
            first = burst[0]
            events.append(
                SpilloverEvent(
                    event_id=_event_id(sig, first.captured_at),
                    entities=list(sig),
                    origin_platform=first.platform,
                    origin_at=first.captured_at,
                    surfaces=surfaces,
                    first_seen_at=first.captured_at,
                    last_seen_at=burst[-1].captured_at,
                    packet_ids=[p.packet_id for p in burst],
                )
            )
    events.sort(key=lambda e: parse_ts(e.first_seen_at))
    return events


def is_spillover(event: SpilloverEvent, min_surfaces: int = 2) -> bool:
    """Re-check helper: an event counts as spillover only on >= N surfaces."""
    return len(event.surfaces) >= min_surfaces
