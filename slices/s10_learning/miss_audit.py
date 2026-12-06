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
