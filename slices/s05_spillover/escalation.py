"""Task 47 — News / court / police / FIR channels as escalation triggers.

Public news, court and police/FIR channels are watched as escalation
triggers: the moment an FIR, court notice or police item matches a creator
story, a minor squabble becomes a high-stakes public story. Only PUBLIC
notices are read — never private case files, DMs, or closed groups.

Trigger classification, in order: ``metrics["notice_kind"]`` (fir/court/
police, set by the collector), else text markers, else None. An FIR is
``high_stakes``; court/police is ``escalated``; a plain news match is
``watch``. ``check_escalation`` returns None when nothing matches — no
alert is better than a false escalation.
"""

from __future__ import annotations

from mittified_monitor.core.models import AssetPacket, utcnow

from .models import EscalationAlert
from .textutil import hours_between, normalize_text

FIR_MARKERS = ("fir registered", "fir lodged", "fir filed", "fir against")
COURT_MARKERS = ("court notice", "court summons", "hearing", "bail")
POLICE_MARKERS = ("police arrested", "police detained", "police case", "police notice")

_TRIGGER_LEVELS = {"fir": "high_stakes", "court": "escalated", "police": "escalated"}


def classify_trigger(packet: AssetPacket) -> str | None:
    """Classify a news packet as fir / court / police / news / None.

    Returns None when the packet is not a news packet at all (wrong
    platform) or carries no trigger marker — it is not an escalation
    trigger, and the caller must not treat it as one.
    """
    if packet.platform != "news":
        return None
    notice = (packet.metrics or {}).get("notice_kind", "")
    if notice in ("fir", "court", "police"):
        return notice
    n_text = normalize_text(packet.text)
    if any(m in n_text for m in FIR_MARKERS):
        return "fir"
    if any(m in n_text for m in COURT_MARKERS):
        return "court"
    if any(m in n_text for m in POLICE_MARKERS):
        return "police"
    return "news"


def check_escalation(
    story_entities: list[str],
    trigger_packets: list[AssetPacket],
    story_at: str,
    window_hours: float = 72.0,
) -> EscalationAlert | None:
    """Return the strongest escalation alert matching the story, or None.

    A trigger matches when it shares at least one story entity and lands
    within ``window_hours`` of the story. FIR beats court/police beats
    plain news; among equal kinds the earliest trigger wins.
    """
    best: EscalationAlert | None = None
    best_rank = -1
    rank = {"fir": 3, "court": 2, "police": 2, "news": 1}
    for packet in trigger_packets:
        kind = classify_trigger(packet)
        if kind is None:
            continue
        shared = [e for e in story_entities if normalize_text(e) in normalize_text(packet.text)]
        if not shared:
            continue
        if abs(hours_between(story_at, packet.captured_at)) > window_hours:
            continue
        if rank[kind] <= best_rank:
            continue
        best_rank = rank[kind]
        level = _TRIGGER_LEVELS.get(kind, "watch")
        best = EscalationAlert(
            alert_id=f"esc-{packet.packet_id}",
            entities=shared,
            trigger_kind=kind,
            trigger_url=packet.source_url,
            trigger_at=packet.captured_at,
            level=level,
            reason=(
                f"{kind.upper()} trigger matches {', '.join(shared)}: "
                f"minor squabble is now a {level.replace('_', ' ')} story."
            ),
            created_at=utcnow(),
        )
    return best
