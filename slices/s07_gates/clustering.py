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

FIX 2 (clustering fallback): the entity-first rule above can never fire
while upstream entity extraction is empty (0 of 1,548 live packets carry
metrics["entities"]), so cluster_packets also merges on a TEXT fallback
when the entity rule does not fire:
  (a) title/text overlap (transcript_overlap) >= 0.25 AND >= 4 shared
      non-hashtag content tokens AND published dates within 2 days; or
  (b) same-creator rule: same normalized creator handle on a creator
      platform (YouTube/Instagram/TikTok/Facebook/X) + >= 1 shared
      distinctive (len >= 3) non-hashtag content token + same published
      day. This catches one creator's clip + post of the same drop.
Threshold justification (measured on the live store, entities stripped):
  the audit's 0.3 title-Jaccard strands one proven FWICE article whose
  best peer overlap is 0.261 (rss-9758511085 <-> rss-2026104306, 6 shared
  content tokens); 0.25 is the lowest threshold that connects all three
  proven groups (FWICE x7, Rajab Butt court-assault x10, Ducky "Reverse"
  pair) while 0.20 only grows the largest cluster (43 -> 48 packets) with
  no proof benefit. The >= 4 shared-content-token floor and the 2-day
  published window are the over-merge brakes, and the hashtag guard below
  is what keeps hashtag-soup posts apart (their transcript_overlap can
  reach 0.67 on tags alone while sharing zero content tokens).
Hashtag guard: content tokens exclude '#' tags and '@' mentions, so two
posts whose text is only near-identical hashtags share zero content
tokens and never merge by either fallback rule. News/podcast feeds are
excluded from the same-creator rule: an outlet is not a creator — the
same outlet publishes many unrelated stories a day, and outlet +
one shared word proved a false merge (Dawn's Adil Raja sentencing story
chaining onto the Rajab Butt assault cluster via outlet + "youtuber"
on the same day).

Entity-graph wiring (second-brain decision, 2026-12-06): the live gates
stage passes min_shared_entities=2 (at 1, FWICE chains into a 628-packet
blob) plus the graph's known creators, and the fallback then fires ONLY
for a pair of brand-new unknown creators — neither packet carries any
entity beyond its own creator-handle key, and neither creator is in the
graph — so unknown creators still enter via the fallback (and are flagged
probation candidates by the gates stage) while known creators and
entity-bearing packets can only merge on shared entities. A handle key
is identity, not a story signal: it is the one entity every packet from
a new creator shares with itself, and alone it can never satisfy
min_shared_entities=2. With known_creators=None the fallback behaves
as before.

Creator-identity wiring (2026-12-06): the gates stage resolves the run's
packets into CreatorIdentity objects (s03_graph.identity.resolve_creators)
ONCE and passes the resulting handle -> canonical-id map as
``creator_identities``. Clustering then operates on canonical creator
ids, not raw handle strings: the same-creator fallback rule and the
known-creator check compare canonical ids, so one person split across
platforms — or across two normalized handles the resolver merged on a
concrete shared signal (same video cross-posted, shared entity, title
overlap) — counts as ONE creator. Without the map, the raw normalized
handle is the creator id (previous behaviour). The entity-subtraction
that decides fallback eligibility still uses the raw normalized handle
key: entities are normalize_entity-normalized, so that comparison must
stay in the entity key space.
Pure local computation on AssetPacket records (core.models). No network.

Deterministic cluster ids (second-brain decision, 2026-12-06): a
cluster's id is ``cluster-<sha256 hex>`` over its earliest primary
URL — see deterministic_cluster_id(). The old index-based ids
("cluster-001", ...) shifted on every rebuild, so the same story got
a new lead_id and the scoring UPSERT treated it as a new lead. The
entity+date alternative was rejected: the live store carries ~0
packets with entities, so (entities, date bucket) would collapse
distinct same-day entity-less stories onto one id.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from mittified_monitor.core.models import AssetPacket, Cluster, Lead

from .normalize import normalize_entity, normalize_tokens

DEFAULT_TIME_WINDOW_HOURS = 72
DEFAULT_MIN_SHARED_ENTITIES = 1
DEFAULT_OVERLAP_THRESHOLD = 0.6

# FIX 2 fallback tuning (see module docstring for the measured justification).
DEFAULT_FALLBACK_OVERLAP_THRESHOLD = 0.25
DEFAULT_FALLBACK_MAX_PUBLISHED_GAP_DAYS = 2.0
DEFAULT_FALLBACK_MIN_SHARED_CONTENT_TOKENS = 4
# Platforms where creator_handle names a person/account. News/podcast feeds
# are outlet feeds, not creators, and are excluded from the same-creator
# rule (see module docstring: the Dawn/Adil Raja false merge).
SAME_CREATOR_PLATFORMS = frozenset({"youtube", "instagram", "tiktok", "facebook", "x"})

# Deterministic cluster ids (second-brain decision, 2026-12-06): a
# cluster's id is derived from its EARLIEST PRIMARY URL, not from its
# position in the run — see deterministic_cluster_id(). The old
# index-based ids ("cluster-001", ...) shifted on every rebuild
# whenever a packet was added, removed, or reordered upstream, so the
# same story got a new lead_id and the scoring UPSERT (keyed on
# lead_id) treated it as a brand-new lead instead of updating the old
# row. The entity+date alternative was rejected: the live store
# carries ~0 packets with metrics["entities"], so entity sets are
# empty (or just the creator-handle key) for nearly every cluster —
# (entities, date bucket) would collapse distinct same-day
# entity-less stories onto one id, and two stories by one creator on
# one day would collide outright. The earliest primary URL is present
# on every packet, unique per post, and immune to entity-extraction
# drift; a growing story keeps its id because later packets never
# change the earliest one.
CLUSTER_ID_HASH_HEX_CHARS = 16  # 64 bits: ~1e-13 collision odds at 2k clusters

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
        try:
            # News feeds carry RFC-2822 dates ("Thu, 03 Dec 2026 06:41:12 GMT").
            dt = parsedate_to_datetime(ts)
        except (TypeError, ValueError, OverflowError):
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _effective_date(packet: AssetPacket) -> datetime | None:
    """Best published date for a packet: metrics["published"] (ISO or
    RFC-2822), else metrics["posted_at"] (Instagram), else captured_at.

    Capture time is when the sweep saw the packet; published time is when
    the story happened, so the fallback merge window runs on this date.
    """
    metrics = packet.metrics or {}
    for key in ("published", "posted_at"):
        raw = metrics.get(key)
        if raw:
            dt = _parse_ts(str(raw))
            if dt is not None:
                return dt
    return _parse_ts(packet.captured_at)


def content_tokens(text: str) -> set[str]:
    """Normalized content tokens: stopwords removed, hashtags and @mentions
    excluded. Tags are routing/labels, not content — two hashtag-soup posts
    can share 5+ tags and still be about different stories, so they must
    contribute zero shared content tokens to any merge decision."""
    return {
        t
        for t in normalize_tokens(text)
        if t not in STOPWORDS and not t.startswith(("#", "@"))
    }


def _same_creator(
    a: AssetPacket,
    b: AssetPacket,
    canonical_a: str | None = None,
    canonical_b: str | None = None,
) -> bool:
    """Same creator account on a creator platform (FIX 2 same-creator rule).

    Handles are compared normalized ("@CreatorAlpha" == "creatoralpha").
    With canonical_a / canonical_b (resolved creator ids from the
    identity wiring) the comparison runs on canonical ids instead, so
    two spellings of one person — or two different normalized handles
    the identity resolver merged on a concrete signal — count as one
    creator. News/podcast feeds are excluded: an outlet handle names a
    publisher, not a creator, and repeats across unrelated stories daily.
    """
    if (a.platform or "").lower() not in SAME_CREATOR_PLATFORMS:
        return False
    if (b.platform or "").lower() not in SAME_CREATOR_PLATFORMS:
        return False
    ha = canonical_a if canonical_a is not None else normalize_entity(
        a.creator_handle or "")
    hb = canonical_b if canonical_b is not None else normalize_entity(
        b.creator_handle or "")
    return bool(ha) and ha == hb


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


def deterministic_cluster_id(member_packets: list[AssetPacket]) -> str:
    """Content-derived cluster id (second-brain decision, 2026-12-06).

    The id is ``cluster-<sha256 hex>`` over the cluster's EARLIEST
    PRIMARY URL — the source_url of the earliest member packet by
    (captured_at, packet_id), the same ordering ``earliest_receipt``
    uses, so the id names the story's origin packet. Two clusters get
    the same id if and only if they share that origin packet (a URL
    names one post, so two different stories never share one), and
    the id is stable across rebuilds, input reorderings, entity
    drift, and story growth: adding later receipts never changes the
    earliest packet. An earliest packet with an empty source_url falls
    back to its packet_id (unique per packet, stable across runs).
    The URL is hashed verbatim (stripped): the same packet always
    carries the same source_url string from its adapter, so no
    canonicalization is needed — but two different URL strings for
    the same post (e.g. with vs without tracking params) would yield
    different ids; that is an upstream adapter concern, not one this
    function can resolve without risking false merges.

    An empty member list hashes the empty key; it never occurs in
    practice (cluster_packets and the merge helpers never emit an
    empty cluster), but the function stays total so a re-key pass
    cannot crash on one.
    """
    earliest: AssetPacket | None = None
    for packet in member_packets:
        if earliest is None or (packet.captured_at or "", packet.packet_id) < (
            earliest.captured_at or "",
            earliest.packet_id,
        ):
            earliest = packet
    if earliest is None:
        key = ""
    else:
        key = (earliest.source_url or "").strip() or earliest.packet_id
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return f"cluster-{digest[:CLUSTER_ID_HASH_HEX_CHARS]}"


def cluster_packets(
    packets: list[AssetPacket],
    time_window_hours: float = DEFAULT_TIME_WINDOW_HOURS,
    min_shared_entities: int = DEFAULT_MIN_SHARED_ENTITIES,
    entity_vocab: set[str] | None = None,
    fallback_overlap_threshold: float = DEFAULT_FALLBACK_OVERLAP_THRESHOLD,
    fallback_max_published_gap_days: float = DEFAULT_FALLBACK_MAX_PUBLISHED_GAP_DAYS,
    fallback_min_shared_content_tokens: int = DEFAULT_FALLBACK_MIN_SHARED_CONTENT_TOKENS,
    known_creators: set[str] | None = None,
    creator_identities: dict[str, str] | None = None,
) -> list[Cluster]:
    """Union-find clustering by shared entity + time proximity (task 61),
    with the FIX 2 text fallback when the entity rule does not fire.

    Two packets join when they share >= min_shared_entities normalized
    entities AND their capture timestamps are within the window. When
    that rule does not fire (entity sets empty, or shared entities below
    threshold), the fallback merges them when EITHER holds:
      (a) transcript_overlap >= fallback_overlap_threshold AND
          >= fallback_min_shared_content_tokens shared non-hashtag
          content tokens AND published dates within
          fallback_max_published_gap_days; OR
      (b) same creator account on a creator platform + >= 1 shared
          distinctive (len >= 3) non-hashtag content token + same
          published day.
    Packets with no entities and no fallback match still form singletons.

    Entity-graph wiring (second-brain decision, 2026-12-06): the live
    gates stage passes min_shared_entities=2 (at 1, FWICE chains into
    a 628-packet blob) plus the graph's known creators, and the fallback
    then fires ONLY for a pair of brand-new unknown creators — neither
    packet carries any entity beyond its own creator-handle key (a
    handle key is identity, not a story signal: it is the one entity
    every packet from a new creator shares with itself, and it alone
    can never satisfy min_shared_entities=2 — counting it as "has
    entities" would lock every new creator out of the fallback
    forever) AND neither creator is in the graph. A known creator's
    packets never merge by fallback (the entity graph already knows
    them; silent text chaining is how the blob formed), and a packet
    WITH story entities never falls back either — below-threshold
    entity overlap is a "no", not a cue to try text.
    ``known_creators=None`` (no graph available, e.g. unit tests / a
    fresh dir) keeps the previous behaviour: every creator counts as
    unknown and the fallback applies as before.
    ``creator_identities=None`` keeps the previous behaviour too: the
    raw normalized handle is the creator id. With the map (built by
    the gates stage from resolve_creators, keyed by normalized raw
    handle), the same-creator rule and the known-creator check compare
    canonical creator ids — one person split across platforms, or
    across two normalized handles the resolver merged on a concrete
    signal, counts as ONE creator.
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
    content_sets = [content_tokens(p.text) for p in packets]
    eff_dates = [_effective_date(p) for p in packets]
    # Fallback eligibility per packet: no entity beyond the packet's
    # own creator-handle key (identity, not a story signal — see the
    # docstring), AND creator unknown to the graph (an empty handle
    # counts as unknown — it names no creator the graph could know).
    # Computed once, not per pair. The known check runs on the
    # canonical creator id (creator_ids) when the identity wiring
    # supplied one; the entity subtraction stays on the raw normalized
    # handle key (handle_keys), the entity key space.
    handle_keys = [normalize_entity(p.creator_handle or "") for p in packets]
    if creator_identities is None:
        creator_ids = handle_keys
    else:
        creator_ids = [
            creator_identities.get(handle_keys[i], handle_keys[i])
            for i in range(n)
        ]
    if known_creators is None:
        fallback_eligible = [
            not (ent_sets[i] - {handle_keys[i]}) for i in range(n)
        ]
    else:
        fallback_eligible = []
        for i in range(n):
            handle = creator_ids[i]
            fallback_eligible.append(
                not (ent_sets[i] - {handle_keys[i]})
                and not (bool(handle) and handle in known_creators)
            )

    for i in range(n):
        for j in range(i + 1, n):
            shared = ent_sets[i] & ent_sets[j]
            if len(shared) >= min_shared_entities:
                ti, tj = times[i], times[j]
                if ti is not None and tj is not None:
                    gap_hours = abs((ti - tj).total_seconds()) / 3600.0
                    if gap_hours <= time_window_hours:
                        union(i, j)
                        continue
            # FIX 2 fallback: only for a pair of brand-new unknown
            # creators (both entity-less, neither in the graph). Any
            # other pair that failed the entity rule stays split.
            if not (fallback_eligible[i] and fallback_eligible[j]):
                continue
            di, dj = eff_dates[i], eff_dates[j]
            if di is None or dj is None:
                continue
            shared_content = content_sets[i] & content_sets[j]
            gap_days = abs((di - dj).total_seconds()) / 86400.0
            if (
                gap_days <= fallback_max_published_gap_days
                and len(shared_content) >= fallback_min_shared_content_tokens
                and transcript_overlap(packets[i].text, packets[j].text)
                >= fallback_overlap_threshold
            ):
                union(i, j)
                continue
            distinctive = {t for t in shared_content if len(t) >= 3}
            if (
                distinctive
                and di.date() == dj.date()
                and _same_creator(
                    packets[i], packets[j], creator_ids[i], creator_ids[j]
                )
            ):
                union(i, j)

    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)

    clusters: list[Cluster] = []
    for members in sorted(groups.values(), key=lambda g: min(g)):
        member_packets = [packets[i] for i in members]
        entities = sorted(set().union(*[ent_sets[i] for i in members])) if members else []
        first_seen = min(
            (p.captured_at for p in member_packets if p.captured_at), default=""
        )
        clusters.append(
            Cluster(
                cluster_id=deterministic_cluster_id(member_packets),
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
