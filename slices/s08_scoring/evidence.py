"""Evidence classification + missing-evidence flags (SOP task 80).

Shared by scoring (task 71), phase detection (task 72) and the Launch Card
picker (task 77). Pure functions over core ``AssetPacket`` records only.

Evidence kinds (derived from core fields, no network, no AI):
  - "primary"       — a verifiable primary receipt: a clip/reel with a
                      source URL, a podcast episode with a source URL
                      (audio receipt, matching the s07 task-70 audio
                      receipt), or a packet explicitly marked
                      evidence=primary/screenshot.
  - "corroboration" — an independent third-party receipt: a news-platform
                      post with a source URL, or evidence=corroboration.
  - "rumor"         — speculative chatter: a text post / comment thread that
                      repeats a claim without a primary receipt.
  - "ignored"       — metric-only snapshots (count_snapshot) carry no
                      narrative volume either way.

FIX 1 (2026-12-06, second-brain decision): kind="reel" counts as a
primary-video receipt exactly like kind="clip" — FB reels, IG Reels and
YT Shorts are short-form video receipts, not rumor. s07
context_from_packets already counts reels as video receipts; this
module (s08) was the one place that did not, so a reel-only lead
scored receipts=0. The kinds list lives here as PRIMARY_VIDEO_KINDS
so every s08 receipt check shares it.

Task 80 rule: a missing receipt is flagged explicitly as
``[MISSING_EVIDENCE] <type>`` on the lead. Nothing is ever guessed or
extrapolated downstream — a flagged lead must be completed by a human or
by a later packet, never by invented content.
"""

from __future__ import annotations

from mittified_monitor.core.models import AssetPacket, Lead

MISSING_EVIDENCE_PREFIX = "[MISSING_EVIDENCE]"

#: Packet kinds that carry a primary-video receipt when they have a
#: source URL (FIX 1): clips AND reels, same treatment.
PRIMARY_VIDEO_KINDS = ("clip", "reel")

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
    if packet.kind in PRIMARY_VIDEO_KINDS and packet.source_url:
        return "primary"
    # FIX 1 (B1, 2026-12-06, 0.0-score root cause): a podcast episode
    # with a source URL is an audio receipt — the s07 task-70 audio
    # receipt ("no primary video/screenshot/news/audio") admits these
    # leads, so the scorer must count each one, per-packet, exactly
    # like a news packet. Without this branch every podcast packet
    # fell through to "ignored" and podcast-only leads scored 0.0.
    # A podcast WITHOUT a URL grants no receipt (same rule as clips).
    # Deliberately NOT added to PRIMARY_VIDEO_KINDS: audio is not
    # video, so it must not satisfy _has_primary_video / the
    # [MISSING_EVIDENCE] primary_video flag. The queue gate's reading
    # is separate: Decision 2 (blocking_missing_evidence) waives the
    # flags for a lead whose packets carry a podcast primary receipt
    # — the stamped flags stay intact, only the gate reads them
    # through has_primary_audio.
    if packet.kind == "podcast" and packet.source_url:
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
    return any(p.kind in PRIMARY_VIDEO_KINDS and p.source_url for p in packets)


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


def has_primary_audio(packets: list[AssetPacket]) -> bool:
    """True when the packet set carries a podcast primary receipt.

    A podcast episode with a source URL is a primary receipt
    (``classify_packet_evidence`` returns "primary" for it) — audio,
    not video. The classifier is the authority here, so a podcast
    without a URL, or one explicitly marked rumor, grants nothing.
    """
    return any(
        p.kind == "podcast" and classify_packet_evidence(p) == "primary"
        for p in packets
    )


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


def blocking_missing_evidence(
    missing_evidence: list[str] | None,
    packets: list[AssetPacket] | None = None,
) -> list[str]:
    """Missing-evidence flags that still block the queue (Decisions 1+2).

    DECISION 1 (Bushra, 2026-12-06 — queue evidence rule, option (a),
    extended 2026-12-06): a news report counts as evidence for
    news-backed leads, so a lead whose receipts include a news report
    satisfies the evidence gate even when it carries
    ``[MISSING_EVIDENCE] primary_video`` — and, since the extension,
    even when it carries ``[MISSING_EVIDENCE] screenshot``. The
    stamped flags are the record of receipts: ``news_report`` is
    present exactly when ``[MISSING_EVIDENCE] news_report`` is absent
    from the flags, so that flag's absence is what waives the other
    two. Nothing else is waived — without a news report, a missing
    screenshot (or a missing primary video) still blocks.

    DECISION 2 (Bushra, 2026-12-06 — second brain): a podcast
    audio/video clip counts as PRIMARY evidence for queue admission,
    same as a news report. A podcast primary receipt therefore
    satisfies the evidence gate exactly the way a news report does:
    when ``packets`` is supplied and carries a podcast primary receipt
    (see :func:`has_primary_audio`), the primary_video, screenshot
    AND news_report flags are all waived — a podcast-only lead carries
    all three flags (audio is not video, not a screenshot, not news),
    so waiving anything less could never admit one, and no mixed
    podcast lead exists in the live store that a narrower waiver
    would admit. Audio is still not video: podcast stays OUT of
    PRIMARY_VIDEO_KINDS, ``missing_receipt_types`` still reports
    primary_video missing for a podcast-only set, and the stamped
    flags are NOT rewritten here — task 80 stamping stays intact,
    only the gate's reading of them changes. Without ``packets`` the
    gate cannot see the audio receipt and falls back to the
    flags-only reading (Decision 1 only); callers that have packets
    must pass them.
    """
    flags = list(missing_evidence or [])
    news_flag = f"{MISSING_EVIDENCE_PREFIX} news_report"
    video_flag = f"{MISSING_EVIDENCE_PREFIX} primary_video"
    screenshot_flag = f"{MISSING_EVIDENCE_PREFIX} screenshot"
    if news_flag not in flags:
        flags = [f for f in flags
                 if f not in (video_flag, screenshot_flag)]
    if packets is not None and has_primary_audio(packets):
        flags = [f for f in flags
                 if f not in (video_flag, screenshot_flag, news_flag)]
    return flags


def flag_missing_evidence(lead: Lead, packets: list[AssetPacket]) -> Lead:
    """Stamp explicit [MISSING_EVIDENCE] flags on the lead (task 80).

    Only flags; never invents content. Existing flags are kept (deduped).
    Returns the same lead object.
    """
    flagged = {f"{MISSING_EVIDENCE_PREFIX} {t}" for t in missing_receipt_types(packets)}
    existing = set(lead.missing_evidence or [])
    lead.missing_evidence = sorted(existing | flagged)
    return lead
