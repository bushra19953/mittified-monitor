"""Lead cards and packaging — SOP tasks 85 and 86.

Task 85: every lead card compresses to a 3-line reality check — who is
involved, what receipt exists, why viewers care today — readable in
under 10 seconds. Enforced: each line caps at ``MAX_LINE_CHARS`` and
the whole card at ``MAX_CARD_CHARS``.

Task 86: each surfaced lead is packaged with its primary clip/post, top
heated comments, and prior mentions from entity history, in one view.
Ranking uses the ``heat`` metric recorded on comment packets (comment
mining and noise pruning are s06's job — this slice never re-mines
phrases, it only orders what is already stored). Without a heat
metric, comments fall back to most-recent-first.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from mittified_monitor.core.models import AssetPacket, Lead

#: Readability caps for the 3-line reality check (task 85).
MAX_LINE_CHARS = 140
MAX_CARD_CHARS = 400
MAX_COMMENTS = 5
MAX_PRIOR_MENTIONS = 5


@dataclass
class LeadPackage:
    """Everything triage needs for one lead, in one view (task 86)."""

    lead: Lead
    primary: AssetPacket | None = None
    comments: list = field(default_factory=list)
    prior_mentions: list = field(default_factory=list)
    missing_evidence: bool = False


def _clip(text: str, limit: int = MAX_LINE_CHARS) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _packet_matches_lead(packet: AssetPacket, lead: Lead) -> bool:
    entities = [str(e) for e in (lead.entities or [])]
    if not entities:
        return False
    handle = (packet.creator_handle or "").strip()
    if handle and handle in entities:
        return True
    text = (packet.text or "").casefold()
    return any(ent.casefold() in text for ent in entities if ent)


def _heat(packet: AssetPacket) -> float:
    try:
        return float((packet.metrics or {}).get("heat", 0) or 0)
    except (TypeError, ValueError):
        return 0.0


def _captured_key(packet: AssetPacket) -> str:
    return packet.captured_at or ""


def reality_check(
    lead: Lead, primary: AssetPacket | None = None
) -> tuple[str, str, str]:
    """The 3-line reality check (task 85).

    Line 1 — WHO: the entities and the surfaces the story spans.
    Line 2 — RECEIPT: the earliest primary receipt, or an explicit
    ``[MISSING_EVIDENCE]`` flag (never a guess).
    Line 3 — WHY NOW: temperature, score, surface count, first-seen
    date. Total card length is capped so it reads in under 10 seconds.
    """
    entities = [str(e) for e in (lead.entities or []) if str(e).strip()]
    platforms = [str(p) for p in (lead.platforms or []) if str(p).strip()]
    who = " · ".join(entities[:3]) if entities else "unknown entities"
    if platforms:
        who += f"  ({', '.join(platforms)})"
    line1 = _clip(who)

    if primary is not None and primary.source_url:
        when = (primary.captured_at or "")[:16].replace("T", " ")
        receipt = f"Receipt: {primary.kind} {when} — {primary.source_url}"
    elif lead.earliest_receipt_url:
        when = (lead.earliest_receipt_at or "")[:16].replace("T", " ")
        receipt = f"Receipt: {when} — {lead.earliest_receipt_url}"
    else:
        receipt = "[MISSING_EVIDENCE] no primary clip/post on record"
    line2 = _clip(receipt)

    temperature = (lead.temperature or "unrated").lower()
    first_seen = (lead.earliest_receipt_at or lead.created_at or "")[:10]
    why = (
        f"{temperature} · score {float(lead.score or 0):.0f} · "
        f"{len(platforms)} surface(s)"
    )
    if first_seen:
        why += f" · first seen {first_seen}"
    if lead.missing_evidence:
        why += " · viewers still asking for proof"
    line3 = _clip(why)

    total = len(line1) + len(line2) + len(line3)
    if total > MAX_CARD_CHARS:
        # Trim the longest line first; the WHO line is never cut below
        # the point where the entities disappear.
        overflow = total - MAX_CARD_CHARS
        line2 = _clip(line2, max(40, len(line2) - overflow))
    return line1, line2, line3


def package_lead(
    lead: Lead, packets: list[AssetPacket]
) -> LeadPackage:
    """Assemble one lead's triage package (task 86).

    Primary = earliest clip/post packet matching the lead. Comments =
    top ``MAX_COMMENTS`` comment-thread packets by recorded heat, then
    recency. Prior mentions = older matching packets (not the primary),
    most recent first, capped at ``MAX_PRIOR_MENTIONS``.
    """
    matching = [p for p in packets if _packet_matches_lead(p, lead)]
    clips = [p for p in matching if p.kind in ("clip", "post")]
    clips.sort(key=_captured_key)
    primary = clips[0] if clips else None

    comments = [p for p in matching if p.kind == "comment_thread"]
    # Heat desc, then most recent first within equal heat.
    comments.sort(key=lambda p: (_heat(p), _captured_key(p)), reverse=True)
    comments = comments[:MAX_COMMENTS]

    # Prior mentions are the non-comment history (comments have their own
    # section above); most recent first, primary excluded.
    prior = [
        p
        for p in matching
        if p.kind != "comment_thread"
        and (primary is None or p.packet_id != primary.packet_id)
    ]
    prior.sort(key=_captured_key, reverse=True)
    prior = prior[:MAX_PRIOR_MENTIONS]

    missing = bool(lead.missing_evidence) or primary is None
    return LeadPackage(
        lead=lead,
        primary=primary,
        comments=comments,
        prior_mentions=prior,
        missing_evidence=missing,
    )
