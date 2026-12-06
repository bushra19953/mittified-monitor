"""Task 44 — Cross-habitat spillover detection.

Detect the moment an incident jumps from TikTok or a small podcast onto
YouTube, Instagram, or News/FIR surfaces. An incident is a packet group
sharing an entity signature; it is a spillover when the group spans at
least ``min_surfaces`` distinct surfaces inside ``window_hours`` of the
first packet. The origin surface is where the earliest packet appeared —
that is the surface the system must learn breaks leads first (task 45).

THE CLOCK IS THE PUBLISHED DATE. Grouping/sorting run on the packet's
effective date — ``metrics["published"]``, else ``metrics["posted_at"]``,
else ``captured_at`` — via the shared helper in ``s07_gates.clustering``
(the same ``_effective_date`` the clustering slice uses, so spillover
and clustering agree on when a story happened). Capture time is only
the fallback when no published date exists. The old capture-time clock
flattened months of backfill into one "event": every packet in the live
store was captured inside ~3 hours, so a 104-packet ``AI`` group whose
published dates span 2024-06-04..2026-12-06 read as a single burst.
Packets with no parseable date on any clock are excluded — a story can
never be built on a guessed date (same rule as ``correlation.py``).

Entity signatures come from the canonical roster (slice s03). Without a
roster, packets cannot be grouped into incidents at all and the function
returns no events — guessing incidents from bare keywords would flood the
feed, so the refusal is explicit, not silent.
"""

from __future__ import annotations

import hashlib
from datetime import datetime

from mittified_monitor.core.models import AssetPacket
from s07_gates.clustering import _effective_date

# Roster hygiene is s03's: the generic-entity stoplist (platforms, family
# words, "AI") that mention_velocity applies before matching.
from s03_graph.mention_velocity import GENERIC_ENTITY_STOPLIST

from .models import SpilloverEvent
from .textutil import normalize_text, parse_ts, to_iso


def build_spillover_roster(snapshot_nodes: list | None) -> list[str]:
    """Roster for :func:`detect_spillover` from graph snapshot nodes.

    Only multi-word phrases survive. ``detect_spillover`` matches
    roster entries as plain substrings of normalized text, so a
    single token like ``"It"``, ``"AI"`` or ``"@No"`` matches inside
    unrelated words and fuses unrelated packets into one fake
    "event": measured on the live store, the raw graph roster
    produced 17 events and would have admitted 25 unrelated
    singletons through the single-clip gate. A whole phrase cannot
    hide inside another word, so phrases are safe under substring
    matching. The s03 generic-entity stoplist applies first, and
    canonical names only are used — node aliases are handle spellings
    (``"duckybhai"``) that match hashtag text and split one story's
    signatures across packets. Known recall gaps (documented, not
    silent): single-token topics such as PUBG/PMGC never form an
    event, and a multi-word outlet name in a packet (``"Pakistan
    Connect"``) can split that packet's signature off its story's
    burst. Returns roster entries in snapshot order, deduplicated.
    """
    roster: list[str] = []
    for node in snapshot_nodes or []:
        name = str((node or {}).get("canonical_name", "") or "")
        key = normalize_text(name)
        if not key or key in GENERIC_ENTITY_STOPLIST:
            continue
        if " " not in key:
            continue
        if name not in roster:
            roster.append(name)
    return roster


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

    Only packets matching at least one roster entity take part. Groups
    are split when a later packet's PUBLISHED date lands more than
    ``window_hours`` after the group's first packet's published date (a
    new flare-up is a new incident, not the old one dragging on). All
    timestamps on the returned events (``origin_at``, ``first_seen_at``,
    ``last_seen_at``, per-surface first-seen) are published-clock times;
    capture time is used only inside ``_effective_date`` as the fallback
    when a packet carries no published date. Events are returned
    earliest-first.
    """
    if not entity_roster:
        return []
    # (packet, effective date) pairs on the publish clock. Packets with
    # no parseable date on any clock are excluded, never guessed.
    dated: list[tuple[AssetPacket, datetime]] = []
    for packet in packets:
        eff = _effective_date(packet)
        if eff is None:
            continue
        dated.append((packet, eff))
    groups: dict[tuple[str, ...], list[tuple[AssetPacket, datetime]]] = {}
    for packet, eff in sorted(dated, key=lambda item: (item[1], item[0].packet_id)):
        sig = _signature(packet, entity_roster)
        if not sig:
            continue
        groups.setdefault(sig, []).append((packet, eff))

    events: list[SpilloverEvent] = []
    for sig, group in groups.items():
        # Split the group into window-bounded bursts on the publish clock.
        # The span is measured from each burst's FIRST packet (strict span,
        # not a chained gap: a slow drumbeat is not one burst).
        bursts: list[list[tuple[AssetPacket, datetime]]] = []
        for packet, eff in group:
            if bursts and (eff - bursts[-1][0][1]).total_seconds() / 3600.0 <= window_hours:
                bursts[-1].append((packet, eff))
            else:
                bursts.append([(packet, eff)])
        for burst in bursts:
            surfaces: dict[str, str] = {}
            for packet, eff in burst:
                surfaces.setdefault(packet.platform, to_iso(eff))
            if len(surfaces) < min_surfaces:
                continue
            first_packet, first_eff = burst[0]
            first_iso = to_iso(first_eff)
            events.append(
                SpilloverEvent(
                    event_id=_event_id(sig, first_iso),
                    entities=list(sig),
                    origin_platform=first_packet.platform,
                    origin_at=first_iso,
                    surfaces=surfaces,
                    first_seen_at=first_iso,
                    last_seen_at=to_iso(burst[-1][1]),
                    packet_ids=[p.packet_id for p, _ in burst],
                )
            )
    events.sort(key=lambda e: parse_ts(e.first_seen_at))
    return events


def is_spillover(event: SpilloverEvent, min_surfaces: int = 2) -> bool:
    """Re-check helper: an event counts as spillover only on >= N surfaces."""
    return len(event.surfaces) >= min_surfaces
