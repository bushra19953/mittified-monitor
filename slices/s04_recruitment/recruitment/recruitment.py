"""Tasks 32-33 — network expansion from verified leads + collision recruitment.

Task 32: on every verified lead, recruit newly tagged editors, podcast
guests, co-hosts and rival responders into the candidate pool.

Task 33: the instant an unknown/small creator clashes with an established big
name (callout, podcast clip, legal notice), recruit them at urgent priority.

Two honest limits, see README: (a) core Lead has no explicit `verified`
flag, so "verified" here is the slice-local rule in `is_verified_lead`
(blocked_reason empty + a live status + an earliest primary receipt);
(b) role tagging is smart reading — Gemini Web (human-side) or a human
produces the structured `tagged_people` input; this module does the
recruitment bookkeeping, never NLP. Detection runs synchronously at event
ingest ("the instant"); the live event feed itself is the spillover slice's
job (s05).
"""

from __future__ import annotations

import re

from mittified_monitor.core.models import Lead

from .aliases import candidate_id_for, normalise_handle
from .models import CollisionEvent, RecruitmentCandidate

# Task 33: explicit callout / legal-notice markers in public post text.
# Detection is deliberately literal — a packet counts as a collision signal
# only when it names the clash outright; nothing is inferred from tone.
CALLOUT_MARKERS = ("callout", "calls out", "called out", "exposes", "exposed")
LEGAL_MARKERS = ("legal notice", "lawyer notice", "lawyer's notice",
                 "sent a notice", "sends a notice")
MENTION_RE = re.compile(r"(?<![\w@])@([A-Za-z_][\w.]{0,29})")

VERIFIED_STATUSES = ("new", "watching", "covered")
COLLISION_KINDS = ("callout", "podcast_clip", "legal_notice")
KNOWN_ROLES = (
    "editor",
    "podcast_guest",
    "co_host",
    "rival_responder",
    "mentioned",
)
BIG_SUBSCRIBER_FLOOR = 200_000  # SOP task 24: rising creators are 10k-200k


def is_verified_lead(lead: Lead) -> bool:
    """Slice-local verified rule (see module docstring).

    A lead counts as verified when nothing blocks it, it is in a live status,
    and it carries an earliest primary receipt URL.
    """
    return (
        lead.blocked_reason == ""
        and lead.status in VERIFIED_STATUSES
        and bool(lead.earliest_receipt_url)
    )


def recruitment_blocked_reason(lead: Lead) -> str:
    """Named refusal reason when a lead is not recruitable (task 32 gate)."""
    if lead.blocked_reason:
        return f"lead_blocked:{lead.blocked_reason}"
    if lead.status not in VERIFIED_STATUSES:
        return f"lead_status_not_recruitable:{lead.status}"
    if not lead.earliest_receipt_url:
        return "lead_missing_earliest_receipt"
    return ""


def recruit_from_lead(
    lead: Lead,
    tagged_people: list[dict] | None = None,
    known_handles: tuple[str, ...] = (),
    now: str = "",
) -> list[RecruitmentCandidate]:
    """Recruit everyone a verified lead newly tags (task 32).

    `tagged_people`: list of {"handle", "role", "evidence_url"} — role one of
    editor / podcast_guest / co_host / rival_responder; anything else is kept
    as role "tagged", never dropped. Lead entities not already known handles
    are recruited as role "mentioned". Unverified leads recruit nobody.
    """
    if not is_verified_lead(lead):
        return []
    known = {normalise_handle(h) for h in known_handles}
    out: list[RecruitmentCandidate] = []
    seen: set[str] = set()

    def _add(handle: str, role: str, evidence_url: str) -> None:
        key = normalise_handle(handle)
        if not key or key in seen or key in known:
            return
        seen.add(key)
        out.append(
            RecruitmentCandidate(
                candidate_id=candidate_id_for(handle),
                handle=key,
                source="verified_lead",
                role=role if role in KNOWN_ROLES else "tagged",
                evidence_url=evidence_url or lead.earliest_receipt_url,
                evidence=f"tagged on verified lead {lead.lead_id}",
                discovered_at=now,
            )
        )

    for person in tagged_people or []:
        _add(
            person.get("handle", ""),
            person.get("role", ""),
            person.get("evidence_url", ""),
        )
    for entity in lead.entities or []:
        _add(str(entity), "mentioned", lead.earliest_receipt_url)
    return out


def find_node_by_handle(nodes, handle: str):
    """Find a graph node by node_id, canonical name, or any alias handle."""
    key = normalise_handle(handle)
    for node in nodes:
        if normalise_handle(node.node_id) == key:
            return node
        if normalise_handle(node.canonical_name) == key:
            return node
        for alias in (node.aliases or {}).values():
            if normalise_handle(alias) == key:
                return node
    return None


def detect_collision(
    event: CollisionEvent,
    nodes,
    big_subscriber_floor: int = BIG_SUBSCRIBER_FLOOR,
    now: str = "",
) -> RecruitmentCandidate | None:
    """Collision-based recruitment (task 33).

    Returns an urgent candidate when an unknown/small creator clashes with an
    established big name via a callout, podcast clip or legal notice.
    Returns None when: the kind is not a collision kind, the "big" name is
    not actually established (unknown or below the floor and not active), or
    both sides are already established big names (no recruitment case).
    """
    if event.kind not in COLLISION_KINDS:
        return None
    big = find_node_by_handle(nodes, event.big_handle)
    big_established = bool(
        big
        and (big.subscribers >= big_subscriber_floor or big.state == "active")
    )
    if not big_established:
        return None
    small = find_node_by_handle(nodes, event.small_handle)
    if small is not None and (
        small.subscribers >= big_subscriber_floor or small.state == "active"
    ):
        return None  # both sides established: a feud, not a recruitment
    small_subs = small.subscribers if small is not None else 0
    return RecruitmentCandidate(
        candidate_id=candidate_id_for(event.small_handle),
        handle=normalise_handle(event.small_handle),
        source="collision",
        role="collision_target",
        priority="urgent",
        subscribers=small_subs,
        evidence_url=event.evidence_url,
        evidence=(
            f"{event.kind} vs {normalise_handle(event.big_handle)} "
            f"(established big name)"
        ),
        discovered_at=now or event.detected_at,
    )


def _packet_text(packet) -> str:
    if isinstance(packet, dict):
        return str(packet.get("text") or "")
    return str(getattr(packet, "text", "") or "")


def _packet_field(packet, name: str, default=""):
    if isinstance(packet, dict):
        return packet.get(name, default)
    return getattr(packet, name, default)


def collision_event_from_packet(packet) -> CollisionEvent | None:
    """Task 33: read a collision signal off one newly arrived packet.

    Two sources, structured first: (1) `metrics["collision"]` — a dict
    with small_handle / big_handle / kind, written by the human/Gemini-Web
    reading that tagged the clash; (2) literal text markers — the packet's
    own creator issues a "callout"/"exposes" or a "legal notice" naming
    another handle with @mention. The packet's creator is the small side;
    the mentioned handle is the big side. Returns None when the packet
    carries no collision signal. `detect_collision` still decides whether
    the clash is a recruitment case (big must be established).
    """
    metrics = _packet_field(packet, "metrics", {}) or {}
    if isinstance(metrics, dict):
        structured = metrics.get("collision")
        if isinstance(structured, dict):
            small = str(structured.get("small_handle") or "")
            big = str(structured.get("big_handle") or "")
            kind = str(structured.get("kind") or "")
            if small and big and kind in COLLISION_KINDS:
                return CollisionEvent(
                    small_handle=small, big_handle=big, kind=kind,
                    evidence_url=str(_packet_field(packet, "source_url", "") or ""),
                    detected_at=str(_packet_field(packet, "captured_at", "") or ""),
                )
    text = _packet_text(packet)
    lowered = text.lower()
    kind = ""
    if any(m in lowered for m in CALLOUT_MARKERS):
        kind = "callout"
    elif any(m in lowered for m in LEGAL_MARKERS):
        kind = "legal_notice"
    if not kind:
        return None
    small = str(_packet_field(packet, "creator_handle", "") or "").strip()
    if not small:
        return None
    mentions = [f"@{m.group(1).rstrip('.')}" for m in MENTION_RE.finditer(text)]
    big = next((m for m in mentions
                if normalise_handle(m) != normalise_handle(small)), "")
    if not big:
        return None
    return CollisionEvent(
        small_handle=small, big_handle=big, kind=kind,
        evidence_url=str(_packet_field(packet, "source_url", "") or ""),
        detected_at=str(_packet_field(packet, "captured_at", "") or ""),
    )
