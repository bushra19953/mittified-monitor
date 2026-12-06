"""Narrative phase-transition detection (SOP task 72).

Phases, in order (core ``Cluster.phase`` values)::

    claim -> response -> counter-receipt -> institutional

Detection is deterministic and rule-based over packet order, creator and
evidence flags — dumb arithmetic, per the SOP engine split. Semantic
judgement ("is this reply really a rebuttal?") belongs to Gemini Web;
this module only stamps the status so triage can read it at a glance.

Classification rules per packet (evaluated in time order):
  - institutional: platform is news, or the text carries an institutional
    marker (FIR / police / court / arrest / legal notice), or the packet is
    explicitly flagged ``metrics["institutional"]``.
  - counter-receipt: a primary receipt (clip / screenshot) that arrives
    AFTER at least one response has already been seen.
  - response: a packet from a different creator than the claim's originator,
    arriving after the claim.
  - claim: everything else (the opening packet is always a claim).

Phases only move forward — a later claim never drags the cluster back.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from mittified_monitor.core.models import AssetPacket, Cluster

from .evidence import classify_packet_evidence

PHASES = ("claim", "response", "counter-receipt", "institutional")

#: Word markers (English + Roman-Urdu spellings seen in the corpus) that
#: signal police / court / institutional action.
INSTITUTIONAL_MARKERS = {
    "fir", "police", "court", "arrest", "arrested", "thana", "notice",
    "legal", "case", "hearing", "courtroom", "jail", "bail", "pesh",
}

_WORD_RE = re.compile(r"[a-z]+")


@dataclass
class PhaseTransition:
    """First entry into a phase: which phase, when, on which packet, why."""

    phase: str
    at: str  # ISO-8601 UTC, packet captured_at
    packet_id: str
    reason: str


def _text_tokens(packet: AssetPacket) -> set[str]:
    return set(_WORD_RE.findall((packet.text or "").lower()))


def _is_institutional(packet: AssetPacket) -> bool:
    metrics = packet.metrics or {}
    if metrics.get("institutional"):
        return True
    if packet.platform == "news":
        return True
    return bool(_text_tokens(packet) & INSTITUTIONAL_MARKERS)


def detect_phases(packets: list[AssetPacket]) -> list[PhaseTransition]:
    """Walk packets in capture order; return each forward phase transition.

    The first packet always opens the ``claim`` phase. Returns [] for an
    empty packet list.
    """
    ordered = sorted(packets, key=lambda p: (p.captured_at, p.packet_id))
    if not ordered:
        return []
    originator = ordered[0].creator_handle
    transitions = [
        PhaseTransition(
            phase="claim",
            at=ordered[0].captured_at,
            packet_id=ordered[0].packet_id,
            reason="opening packet",
        )
    ]
    current = 0  # index into PHASES
    seen_response = False

    for packet in ordered[1:]:
        if _is_institutional(packet):
            target, reason = 3, "institutional marker (news/police/court)"
        elif (
            seen_response
            and classify_packet_evidence(packet) == "primary"
        ):
            target, reason = 2, "primary receipt after a response"
        elif packet.creator_handle != originator:
            target, reason = 1, f"reply from {packet.creator_handle}"
        else:
            continue
        if target == 1:
            seen_response = True
        if target > current:
            current = target
            transitions.append(
                PhaseTransition(
                    phase=PHASES[target],
                    at=packet.captured_at,
                    packet_id=packet.packet_id,
                    reason=reason,
                )
            )
    return transitions


def current_phase(packets: list[AssetPacket]) -> str:
    """Highest phase reached by this packet set ('claim' when empty)."""
    transitions = detect_phases(packets)
    return transitions[-1].phase if transitions else "claim"


def apply_to_cluster(cluster: Cluster, packets: list[AssetPacket]) -> Cluster:
    """Stamp the detected phase onto a core Cluster (task 72)."""
    cluster.phase = current_phase(packets)
    return cluster
