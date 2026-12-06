"""Event clustering, duplicate collapse, earliest-receipt stamping.

SOP tasks 61, 63, 64 — Pillar 4 (signal-to-noise).

- Task 61: group packets into event clusters by SHARED ENTITY co-occurrence
  + time proximity. Deliberately NOT keyword lists: two packets cluster only
  when they share >= 1 normalized entity AND were captured within the time
  window. A shared keyword with no shared entity never clusters.
- Task 63: collapse duplicate re-uploads, clip channels and reaction mirrors
  into their single origin cluster by transcript overlap + timestamps.
  The earliest packet is the origin; later overlaps are marked duplicates.
- Task 64: stamp every merged story packet with the earliest primary
  receipt (earliest origin packet's timestamp + URL) so copycat reaction
  channels never masquerade as fresh news.

Pure local computation on AssetPacket records (core.models). No network.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from mittified_monitor.core.models import AssetPacket, Cluster, Lead

from .normalize import normalize_entity, normalize_tokens

DEFAULT_TIME_WINDOW_HOURS = 72
DEFAULT_MIN_SHARED_ENTITIES = 1
DEFAULT_OVERLAP_THRESHOLD = 0.6

# Small stopword set (English + Roman Urdu) so transcript overlap measures
# content, not glue words.
STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "is", "are",
    "was", "yeh", "ye", "wo", "woh", "aur", "hai", "ka", "ki", "ko",
    "mein", "me", "ne", "se", "ke", "kya", "jo", "toh", "bhi", "ya",
    "yeh", "iska", "uski", "ap", "aap", "video", "full",
}


def _parse_ts(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def packet_entities(packet: AssetPacket, entity_vocab: set[str] | None = None) -> set[str]:
    """Normalized entity keys for one packet.

    Primary source: packet.metrics["entities"] (upstream entity extraction,
    owned by the graph slice). Fallback: match the packet text against a
    supplied entity vocabulary. With neither, the packet carries no entities
    and cannot cluster by entity (task 61 is entity-first by design).
    """
    raw = packet.metrics.get("entities") or []
    if raw:
        return {normalize_entity(str(e)) for e in raw if normalize_entity(str(e))}
    if entity_vocab:
        tokens = set(normalize_tokens(packet.text))
        return {e for e in entity_vocab if e in tokens}
    return set()


def transcript_overlap(a: str, b: str) -> float:
    """Token-set Jaccard on normalized content tokens (stopwords removed)."""
    ta = {t for t in normalize_tokens(a) if t not in STOPWORDS}
    tb = {t for t in normalize_tokens(b) if t not in STOPWORDS}
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def cluster_packets(
    packets: list[AssetPacket],
    time_window_hours: float = DEFAULT_TIME_WINDOW_HOURS,
    min_shared_entities: int = DEFAULT_MIN_SHARED_ENTITIES,
    entity_vocab: set[str] | None = None,
) -> list[Cluster]:
    """Union-find clustering by shared entity + time proximity (task 61).

    Two packets join when they share >= min_shared_entities normalized
    entities AND their capture timestamps are within the window. Packets
    with no entities form singleton clusters (never merged on keywords).
    """
    n = len(packets)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    ent_sets = [packet_entities(p, entity_vocab) for p in packets]
    times = [_parse_ts(p.captured_at) for p in packets]

    for i in range(n):
        for j in range(i + 1, n):
            shared = ent_sets[i] & ent_sets[j]
            if len(shared) < min_shared_entities:
                continue
            ti, tj = times[i], times[j]
            if ti is None or tj is None:
                continue
            gap_hours = abs((ti - tj).total_seconds()) / 3600.0
            if gap_hours <= time_window_hours:
                union(i, j)

    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)

    clusters: list[Cluster] = []
    for idx, members in enumerate(sorted(groups.values(), key=lambda g: min(g))):
        member_packets = [packets[i] for i in members]
        entities = sorted(set().union(*[ent_sets[i] for i in members])) if members else []
        first_seen = min(
            (p.captured_at for p in member_packets if p.captured_at), default=""
        )
        clusters.append(
            Cluster(
                cluster_id=f"cluster-{idx + 1:03d}",
                packet_ids=[p.packet_id for p in member_packets],
                entities=entities,
                first_seen_at=first_seen,
            )
        )
    return clusters


@dataclass
class DedupeResult:
    """Outcome of collapsing one cluster's re-uploads / mirrors (task 63)."""

    origin_packet_id: str
    duplicate_of: dict[str, str] = field(default_factory=dict)
    # packet_id -> origin packet_id it duplicates (origin maps to itself
    # only when it is the sole packet; otherwise origin is absent here).
    dropped_packet_ids: list[str] = field(default_factory=list)


def collapse_duplicates(
    cluster_packets_list: list[AssetPacket],
    overlap_threshold: float = DEFAULT_OVERLAP_THRESHOLD,
) -> DedupeResult:
    """Collapse re-uploads / clip channels / reaction mirrors (task 63).

    Packets are ordered by capture time. A packet is a duplicate of the
    earliest earlier packet whose normalized transcript overlaps it at or
    above the threshold. The earliest packet of a cluster is always the
    origin and is never a duplicate.
    """
    ordered = sorted(
        cluster_packets_list,
        key=lambda p: (p.captured_at or "", p.packet_id),
    )
    if not ordered:
        return DedupeResult(origin_packet_id="")
    origin = ordered[0]
    result = DedupeResult(origin_packet_id=origin.packet_id)
    anchors: list[AssetPacket] = [origin]
    for pkt in ordered[1:]:
        dup_of = None
        for anchor in anchors:
            if transcript_overlap(pkt.text, anchor.text) >= overlap_threshold:
                dup_of = anchor.packet_id
                break
        if dup_of is not None:
            result.duplicate_of[pkt.packet_id] = dup_of
            result.dropped_packet_ids.append(pkt.packet_id)
        else:
            anchors.append(pkt)
    return result


def earliest_receipt(
    cluster_packets_list: list[AssetPacket],
    dedupe: DedupeResult | None = None,
) -> tuple[str, str]:
    """Earliest primary receipt (timestamp, URL) for a merged packet (task 64).

    The receipt is the origin packet of the earliest dedupe group — i.e. the
    first packet that is not itself a duplicate of an earlier one. With no
    dedupe result, it is simply the earliest packet by capture time.
    """
    if not cluster_packets_list:
        return "", ""
    ordered = sorted(
        cluster_packets_list,
        key=lambda p: (p.captured_at or "", p.packet_id),
    )
    if dedupe is not None and dedupe.origin_packet_id:
        for pkt in ordered:
            if pkt.packet_id == dedupe.origin_packet_id:
                return pkt.captured_at, pkt.source_url
    first = ordered[0]
    return first.captured_at, first.source_url


def apply_receipt_stamp(lead: Lead, packets: list[AssetPacket]) -> Lead:
    """Stamp a Lead with its cluster's earliest primary receipt (task 64).

    Runs the dedupe first so the stamp points at the origin, never at a
    copycat reaction mirror. Mutates and returns the lead.
    """
    dedupe = collapse_duplicates(packets)
    at, url = earliest_receipt(packets, dedupe)
    lead.earliest_receipt_at = at
    lead.earliest_receipt_url = url
    return lead
