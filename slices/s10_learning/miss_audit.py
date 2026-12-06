"""Task 97 — Weekly miss-audit vs fast-moving commentary peers.

Compares what peers covered against what we covered/killed, and feeds
every missed rising creator, slang phrase, or regional cluster straight
into the auto-learner. Peer items are RECORDED data (fixtures or s05/s06
output); this module never fetches peer content itself.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

from mittified_monitor.core.models import utcnow
from mittified_monitor.core.store import JsonlStore

from .learning import Weights

AUDIT_INTERVAL_DAYS = 7
SLANG_BOOST = 1.15

#: Peer creators whose recorded packets feed the miss-audit (task 97).
#: Keys are lowercased, "@"-stripped creator handles as they appear in
#: packets.jsonl; values are the display peer names used in PeerItem.
PEER_HANDLES = {
    "khabri 2.0": "Khabri 2.0",
    "soomro says": "Soomro Says",
    "soomrosays": "Soomro Says",
    "duckybhai": "Ducky",
    "duckybhaivlogs": "Ducky",
    "raajabbutt1": "Rajab",
    "rajabbutt.pk": "Rajab",
}

#: Title words that are not entities (hashtags / generic news words).
_GENERIC_WORDS = {
    "pakistan", "pakistani", "news", "breaking", "breakingnews",
    "celebritynews", "pakistanidrama", "pakistanicelebrities",
    "mittified", "trending", "video", "watch", "latest", "update",
    "exclusive", "viral", "shorts", "celebrity", "celebrities",
    "nayikhabar", "sistology",
}


def _peer_entities(text: str) -> list[str]:
    """Entities for a peer item, derived from its recorded title.

    Significant title words (len >= 4, generic noise removed), in
    first-seen order, capped at 5 — labelled derived, never invented:
    packets carry no entity field, so the title words ARE the recorded
    evidence of what the peer covered.
    """
    import re

    seen: list[str] = []
    for word in re.findall(r"[a-z0-9]{4,}", (text or "").lower()):
        if word in _GENERIC_WORDS or word in seen:
            continue
        seen.append(word)
        if len(seen) >= 5:
            break
    return seen


def _entities_from_known(text: str, known_entities) -> list[str]:
    """Peer-item entities grounded in the recorded entity graph.

    A known entity (graph canonical name / alias) counts when EVERY
    significant word of its name appears in the title — so "Rajab
    Butt" matches a title naming Rajab Butt, while a bare title word
    like "angry" never becomes an "entity". This is the preferred
    path whenever the graph is on disk; the title-keyword fallback
    above is only for stores with no graph yet.
    """
    import re

    lowered = (text or "").lower()
    found: list[str] = []
    for name in known_entities or []:
        display = str(name).strip()
        if not display:
            continue
        # Recruitment candidates must be people/shows, not outlets,
        # platforms or one-word noise: multi-word names only, and no
        # outlet markers (news / HD / TV / .com). Single-word graph
        # names ('fir', 'youtube', 'india') are real nodes but far too
        # ambiguous to recruit on — they stay out of the audit.
        words = display.lower().split()
        if len(words) < 2:
            continue
        if display.lower().endswith((".com", ".pk", ".tv")):
            continue
        if set(words) & {"news", "hd", "tv", "live", "channel"}:
            continue
        parts = [p for p in re.findall(r"[a-z0-9]+", display.lower())
                 if len(p) >= 3]
        if parts and all(p in lowered for p in parts):
            if display not in found:
                found.append(display)
        if len(found) >= 5:
            break
    return found


def build_peer_items(packets: list[dict],
                     known_entities=None) -> list[PeerItem]:
    """PeerItems from RECORDED packets (task 97).

    One item per peer clip/post/reel (comments and podcasts excluded —
    a comment is not a peer story, a podcast is not a peer upload).
    ``published_at`` comes from the packet's own ``published`` /
    ``posted_at`` metric; ``views`` from ``metrics.views`` when the
    collector recorded one (0 otherwise — never guessed). Peers are
    Khabri 2.0, Soomro Says, Ducky and Rajab, the fast-moving
    commentary peers the audit compares us against. When
    ``known_entities`` (graph canonical names) is given, entities are
    grounded in the graph; otherwise they fall back to derived title
    keywords (see ``_peer_entities``).
    """
    items: list[PeerItem] = []
    for row in packets or []:
        if not isinstance(row, dict):
            continue
        if row.get("kind") in ("comment", "comment_thread", "podcast"):
            continue
        peer = PEER_HANDLES.get(
            str(row.get("creator_handle", "")).strip().lower().lstrip("@"))
        if peer is None:
            continue
        metrics = row.get("metrics") or {}
        text = str(row.get("text", ""))
        entities = (_entities_from_known(text, known_entities)
                    if known_entities else _peer_entities(text))
        items.append(PeerItem(
            peer=peer,
            title=text,
            entities=entities,
            slang=[],
            region="",
            published_at=str(metrics.get("published")
                             or metrics.get("posted_at") or ""),
            views=int(metrics.get("views", 0) or 0),
        ))
    return items


def write_peer_items(base: str) -> dict:
    """Build peer items from the store and persist them (task 97).

    Appends to ``peer_items.jsonl`` (the file ``--miss-audit`` reads),
    deduped by (peer, title) so re-runs add only new peer stories.
    Returns {"built": n, "recorded": n}. When the store holds no peer
    packets at all, nothing is written and the audit honestly reports
    nothing to audit.
    """
    from mittified_monitor.core.store import JsonlStore

    packets = JsonlStore("packets", base=base).read_all()
    # Ground peer entities in the recorded entity graph when it exists
    # (graph_state snapshots carry canonical names + aliases); without
    # it the builder falls back to derived title keywords.
    known: list[str] = []
    for rec in JsonlStore("graph_state", base=base).read_all():
        if not isinstance(rec, dict):
            continue
        nodes = rec.get("nodes", [rec] if "canonical_name" in rec else [])
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if node.get("canonical_name"):
                known.append(str(node["canonical_name"]))
            for alias in (node.get("aliases") or {}).values():
                known.append(str(alias))
    items = build_peer_items(packets, known_entities=known or None)
    store = JsonlStore("peer_items", base=base)
    known = {
        (str(r.get("peer", "")), str(r.get("title", "")))
        for r in store.read_all() if isinstance(r, dict)
    }
    recorded = 0
    for item in items:
        key = (item.peer, item.title)
        if key in known:
            continue
        store.append({
            "peer": item.peer, "title": item.title,
            "entities": item.entities, "slang": item.slang,
            "region": item.region, "published_at": item.published_at,
            "views": item.views,
        })
        known.add(key)
        recorded += 1
    return {"built": len(items), "recorded": recorded}


@dataclass
class PeerItem:
    """One peer-covered story (slice-local, recorded data only)."""
    peer: str
    title: str
    entities: list = field(default_factory=list)
    slang: list = field(default_factory=list)
    region: str = ""  # e.g. "gaming", "rap", "punjab", "civic"
    published_at: str = ""
    views: int = 0


@dataclass
class MissReport:
    """What the audit found we missed (slice-local)."""
    week_of: str
    missed_creators: list = field(default_factory=list)
    missed_slang: list = field(default_factory=list)
    missed_clusters: list = field(default_factory=list)
    checked_peers: int = 0
    missed_items: int = 0


def audit_due(last_audit_at: str, now: str | None = None) -> bool:
    """True when 7+ days have passed since the last weekly audit."""
    if not last_audit_at:
        return True
    try:
        last = datetime.fromisoformat(last_audit_at)
    except ValueError:
        return True
    current = datetime.fromisoformat(now) if now else datetime.now(timezone.utc)
    return (current - last) >= timedelta(days=AUDIT_INTERVAL_DAYS)


def audit_misses(our_lead_entities, peer_items, known_entities,
                 known_slang, week_of: str | None = None) -> MissReport:
    """Find peer stories we never covered and what they introduce.

    ``our_lead_entities``: entities on leads we covered/watched/killed.
    ``known_entities`` / ``known_slang``: what the graph/learner already
    knows. A peer item is a miss when none of its entities appear in our
    leads.
    """
    ours = {str(e).strip().lower() for e in our_lead_entities or []}
    known_e = {str(e).strip().lower() for e in known_entities or []}
    known_s = {str(s).strip().lower() for s in known_slang or []}
    report = MissReport(
        week_of=week_of or utcnow()[:10],
        checked_peers=len(peer_items or []),
    )
    for item in peer_items or []:
        entities = [str(e).strip().lower() for e in item.entities or []]
        if any(e in ours for e in entities):
            continue  # we covered something in this story
        report.missed_items += 1
        for e in entities:
            if e and e not in known_e and e not in report.missed_creators:
                report.missed_creators.append(e)
        for s in (item.slang or []):
            s = str(s).strip().lower()
            if s and s not in known_s and s not in report.missed_slang:
                report.missed_slang.append(s)
        if item.region and item.region not in report.missed_clusters:
            report.missed_clusters.append(item.region)
    return report


def apply_miss_report(weights: Weights, report: MissReport,
                      candidate_store: JsonlStore | None = None,
                      audit_store: JsonlStore | None = None) -> dict:
    """Feed a miss report into the auto-learner (task 97).

    Missed creators go to the candidate pool (JSONL), missed slang gets a
    weight boost, and the audit itself is ledgered. Returns a summary.
    """
    from .learning import _clamp

    changes: dict[str, tuple[float, float]] = {}
    for phrase in report.missed_slang:
        feature = f"slang:{phrase}"
        old = weights.get(feature)
        new = _clamp(old * SLANG_BOOST)
        weights.features[feature] = new
        changes[feature] = (old, new)
    weights.save()
    if candidate_store is not None:
        for creator in report.missed_creators:
            candidate_store.append({
                "candidate": creator, "source": "miss-audit",
                "week_of": report.week_of, "recorded_at": utcnow(),
            })
    if audit_store is not None:
        audit_store.append(asdict(report))
    return {
        "week_of": report.week_of,
        "missed_creators": len(report.missed_creators),
        "missed_slang": len(report.missed_slang),
        "missed_clusters": len(report.missed_clusters),
        "weight_changes": changes,
    }
