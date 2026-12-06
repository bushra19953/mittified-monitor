"""Evidence classification + missing-evidence flags (SOP task 80).

Shared by scoring (task 71), phase detection (task 72) and the Launch Card
picker (task 77). Pure functions over core ``AssetPacket`` records only.

Evidence kinds (derived from core fields, no network, no AI):
  - "primary"       — a verifiable primary receipt: a clip with a source URL,
                      or a packet explicitly marked evidence=primary/screenshot.
  - "corroboration" — an independent third-party receipt: a news-platform
                      post with a source URL, or evidence=corroboration.
  - "rumor"         — speculative chatter: a text post / comment thread that
                      repeats a claim without a primary receipt.
  - "ignored"       — metric-only snapshots (count_snapshot) carry no
                      narrative volume either way.

Task 80 rule: a missing receipt is flagged explicitly as
``[MISSING_EVIDENCE] <type>`` on the lead. Nothing is ever guessed or
extrapolated downstream — a flagged lead must be completed by a human or
by a later packet, never by invented content.
"""

from __future__ import annotations

from mittified_monitor.core.models import AssetPacket, Lead

MISSING_EVIDENCE_PREFIX = "[MISSING_EVIDENCE]"

#: Receipt types a lead packet is expected to carry (task 80).
RECEIPT_TYPES = ("primary_video", "screenshot", "news_report")


def classify_packet_evidence(packet: AssetPacket) -> str:
    """Return 'primary' | 'corroboration' | 'rumor' | 'ignored'."""
    evidence = (packet.metrics or {}).get("evidence", "")
    if evidence in ("primary", "screenshot"):
        return "primary"
    if evidence == "corroboration":
        return "corroboration"
    if evidence == "rumor":
        return "rumor"
    if packet.kind == "count_snapshot":
        return "ignored"
    if packet.kind == "clip" and packet.source_url:
        return "primary"
    if packet.platform == "news" and packet.kind == "post" and packet.source_url:
        return "corroboration"
    if packet.kind in ("post", "comment_thread"):
        return "rumor"
    return "ignored"


def evidence_counts(packets: list[AssetPacket]) -> dict:
    """Count receipts vs speculative volume.

    Returns {"primary": n, "corroboration": n, "rumor": n,
    "receipts": n, "ignored": n} where receipts = primary + corroboration.
    """
    counts = {"primary": 0, "corroboration": 0, "rumor": 0, "ignored": 0}
    for packet in packets:
        counts[classify_packet_evidence(packet)] += 1
    counts["receipts"] = counts["primary"] + counts["corroboration"]
    return counts


def _has_primary_video(packets: list[AssetPacket]) -> bool:
    return any(p.kind == "clip" and p.source_url for p in packets)


def _has_screenshot(packets: list[AssetPacket]) -> bool:
    for p in packets:
        metrics = p.metrics or {}
        if metrics.get("evidence") == "screenshot":
            return True
        if p.kind == "post" and metrics.get("has_image"):
            return True
    return False


def _has_news_report(packets: list[AssetPacket]) -> bool:
    return any(p.platform == "news" and p.source_url for p in packets)


def missing_receipt_types(packets: list[AssetPacket]) -> list[str]:
    """Receipt types (task 80) absent from this packet set."""
    missing = []
    if not _has_primary_video(packets):
        missing.append("primary_video")
    if not _has_screenshot(packets):
        missing.append("screenshot")
    if not _has_news_report(packets):
        missing.append("news_report")
    return missing


def flag_missing_evidence(lead: Lead, packets: list[AssetPacket]) -> Lead:
    """Stamp explicit [MISSING_EVIDENCE] flags on the lead (task 80).

    Only flags; never invents content. Existing flags are kept (deduped).
    Returns the same lead object.
    """
    flagged = {f"{MISSING_EVIDENCE_PREFIX} {t}" for t in missing_receipt_types(packets)}
    existing = set(lead.missing_evidence or [])
    lead.missing_evidence = sorted(existing | flagged)
    return lead
