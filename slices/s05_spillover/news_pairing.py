"""Task 42 — Pair creator feeds with news / FIR / court / TV.

Creator feeds are paired equally with Pakistani/Indian local news desks,
FIR/court notices and TV outlets so off-platform scandals never catch the
channel late. Pairing is by shared entities inside a time window.

Entity matching: callers pass the canonical entity roster (owned by slice
s03, the living graph). When no roster is supplied the fallback is shared
rare-token overlap (Jaccard >= ``min_jaccard``) — weaker, and flagged as
such in ``pair_kind`` only by the absence of ``shared_entities``.

The news-desk registry is plain JSON the operator can inspect and edit
(task 16). Default desks are generic kinds only — no outlet is presumed.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from mittified_monitor.core.models import AssetPacket

from .models import NewsPair
from .textutil import hours_between, jaccard, normalize_text

# Plain-text desk registry: desk_id -> {kind, region, notes}.
# Kinds: news | tv | fir | court | police. Region: pk | in | other.
DEFAULT_DESKS: dict[str, dict] = {
    "pk_tv_desk": {"kind": "tv", "region": "pk", "notes": "Pakistani TV news desk"},
    "pk_print_desk": {"kind": "news", "region": "pk", "notes": "Pakistani print/online desk"},
    "in_tv_desk": {"kind": "tv", "region": "in", "notes": "Indian TV news desk"},
    "in_print_desk": {"kind": "news", "region": "in", "notes": "Indian print/online desk"},
    "pk_fir_notices": {"kind": "fir", "region": "pk", "notes": "Public FIR / police notices"},
    "pk_court_notices": {"kind": "court", "region": "pk", "notes": "Public court notices"},
    "in_fir_notices": {"kind": "fir", "region": "in", "notes": "Public FIR / police notices"},
}


@dataclass
class NewsDesk:
    desk_id: str
    kind: str  # news | tv | fir | court | police
    region: str = "pk"  # pk | in | other
    notes: str = ""


def load_desks(path: str | None = None) -> list[NewsDesk]:
    """Load the desk registry from a JSON file; fall back to DEFAULT_DESKS.

    File format: {"desk_id": {"kind": ..., "region": ..., "notes": ...}}.
    A missing or malformed file never crashes the pairing — it logs nothing
    and uses the defaults (pairing must not stall on config).
    """
    raw: dict = dict(DEFAULT_DESKS)
    if path and os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                raw.update(loaded)
        except (OSError, ValueError):
            pass
    desks = []
    for desk_id, spec in raw.items():
        if isinstance(spec, dict) and spec.get("kind"):
            desks.append(
                NewsDesk(
                    desk_id=desk_id,
                    kind=str(spec["kind"]),
                    region=str(spec.get("region", "pk")),
                    notes=str(spec.get("notes", "")),
                )
            )
    return desks


def desk_kind_for_packet(packet: AssetPacket, desks: list[NewsDesk]) -> str:
    """Resolve a news packet to a desk kind.

    Collectors tag the desk in ``metrics["desk_id"]``; otherwise the packet
    ``metrics["notice_kind"]`` (fir/court/police) wins; otherwise "news".
    """
    desk_id = (packet.metrics or {}).get("desk_id", "")
    for desk in desks:
        if desk.desk_id == desk_id:
            return desk.kind
    notice = (packet.metrics or {}).get("notice_kind", "")
    if notice in ("fir", "court", "police"):
        return notice
    return "news"


def _shared_entities(text_a: str, text_b: str, roster: list[str]) -> list[str]:
    found = []
    for entity in roster:
        n_entity = normalize_text(entity)
        if n_entity and n_entity in normalize_text(text_a) and n_entity in normalize_text(text_b):
            found.append(entity)
    return found


def pair_with_news(
    creator_packets: list[AssetPacket],
    news_packets: list[AssetPacket],
    desks: list[NewsDesk] | None = None,
    entity_roster: list[str] | None = None,
    window_hours: float = 72.0,
    min_jaccard: float = 0.35,
) -> list[NewsPair]:
    """Pair each creator packet with matching news/FIR/court/TV packets.

    A pair needs shared entities (roster path) or, without a roster, a
    token-Jaccard >= ``min_jaccard`` — and the two packets must fall within
    ``window_hours`` of each other. Pairs are returned newest-first by the
    creator packet's capture time.
    """
    desks = desks if desks is not None else load_desks()
    roster = entity_roster or []
    pairs: list[NewsPair] = []
    for creator in creator_packets:
        for news in news_packets:
            gap = abs(hours_between(creator.captured_at, news.captured_at))
            if gap > window_hours:
                continue
            if roster:
                shared = _shared_entities(creator.text, news.text, roster)
                if not shared:
                    continue
            else:
                if jaccard(creator.text, news.text) < min_jaccard:
                    continue
                shared = []
            pairs.append(
                NewsPair(
                    creator_packet_id=creator.packet_id,
                    news_packet_id=news.packet_id,
                    shared_entities=shared,
                    time_gap_hours=round(gap, 2),
                    pair_kind=desk_kind_for_packet(news, desks),
                )
            )
    pairs.sort(
        key=lambda p: next(
            (c.captured_at for c in creator_packets if c.packet_id == p.creator_packet_id),
            "",
        ),
        reverse=True,
    )
    return pairs
