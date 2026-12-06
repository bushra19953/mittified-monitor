"""First-50-comment gap mining for the HUMAN route (SOP tasks 65/78/96).

Two honest routes feed comment analysis in this system:

1. **API route** (:mod:`youtube_api`) — real comment text, fetched with
   a YouTube Data API key. When the key exists, threads arrive with
   ``source="public"`` and this module mines them directly.
2. **Human route** (this module + ``s08``'s Gemini batch exporter) —
   Gemini Web reads the public comment section in the operator's own
   browser. The app never sees the comments; it only prepares the
   <= 5-item batch (video URL + the checklist below) and records the
   human's answer back as a manual finding.

This module is the gap-mining half of the human route. It builds on
the batch shape ``s08_scoring.gemini_batch.comment_gap_item`` already
wired (``{item_id, kind: "comment_gap", comments, source_url}``) and
adds what SOP tasks 65/78/96 need and s08 does not have:

- a **per-video checklist** spelling out exactly what gap to look for
  (unanswered ``"proof?"`` / ``"full clip?"`` / ``"biased"`` demands,
  a missing primary receipt, an upstream origin Khabri skipped — task
  65; dormant-Khabri-YT orphaned demand — task 96);
- **eligibility**: only videos Khabri 2.0 already covered (task 65:
  never race them on stale echoes — beat them on the gap they left)
  or dormant-Khabri-YT videos (task 96) are mined; everything else is
  skipped with a named reason, never silently dropped;
- **recording**: the human's answer comes back as a finding with
  ``evidence: "rumor"`` and ``origin: "gemini_web_human_reading"`` —
  a human summary is NOT a primary receipt, so it can never inflate
  a score (same rule as HUMAN_WORKFLOW.md). Human-quoted comments
  are stored with ``source="manual_tip"`` (task 59: manual inputs
  only) and carry that provenance everywhere downstream.

Rules enforced here (same as s08's batcher):
- at most **50 comments** per item (SOP task 78: first-50 mining);
- at most **5 items** per batch (``MAX_BATCH_ITEMS``);
- an item with no comments and no source URL is refused — an empty
  mining request is a defect, not a batch;
- no network I/O, no AI API calls. The human reads; this code only
  prepares and files.
"""

from __future__ import annotations

from .comment_models import Comment, CommentThread
from .privacy import PrivacyViolation, submit_manual_tip

MAX_COMMENTS_PER_ITEM = 50
MAX_BATCH_ITEMS = 5

#: Gap kinds the human may report (SOP tasks 65/96). Anything else is
#: refused at record time — a free-text gap label would silently
#: invent a new category downstream.
GAP_KINDS = frozenset({
    "proof",          # unanswered "proof?" / "suboot dikhao?" demand
    "full_clip",      # unanswered "full clip?" / "poora video kahan?" demand
    "biased",         # "biased" / one-sided-coverage accusation
    "missing_receipt",  # story has no primary receipt at all
    "upstream_origin",  # an earlier origin (IG story / X / FB) Khabri skipped
    "unanswered_question",  # any other repeated unanswered question
    "no_gap",         # read it: comments hold no gap worth chasing
})

#: What Gemini Web (human-side) must check in the first 50 comments.
#: Kept verbatim-friendly: the operator pastes the batch .md into
#: Gemini Web as-is.
GAP_CHECKLIST = [
    "Read the FIRST 50 comments (newest first). Quote the exact words "
    "of any comment asking for proof ('proof?', 'suboot dikhao', "
    "'receipts?') — how many ask, and has the creator or anyone "
    "answered them?",
    "Quote any comment asking for the full clip / full video "
    "('full clip?', 'poora video kahan hai?') — is the clip missing?",
    "Quote any comment calling the coverage biased or one-sided "
    "('biased', 'ek taraf', 'propaganda') — what do they say is missing?",
    "Is there a primary receipt (original clip, screenshot, FIR/news "
    "link) anywhere in the comments? If yes, quote the link or say "
    "who posted it. If no, say MISSING_RECEIPT.",
    "Does any comment point to an EARLIER origin (an Instagram story, "
    "an X post, a Facebook post) that came before this video? Quote it "
    "with its link if there is one.",
    "What is the single most-repeated unanswered question in these "
    "50 comments? Quote it.",
]


def _thread_comments(thread: CommentThread) -> list:
    return list((thread or {}).comments if hasattr(thread, "comments")
                else (thread or {}).get("comments") or [])


def comment_gap_item(thread: CommentThread, *, khabri_covered: bool,
                     competitor: str = "Khabri 2.0",
                     dormant_khabri_yt: bool = False) -> dict:
    """One first-50 comment-gap mining item for Gemini Web.

    ``thread`` is a CommentThread already fetched (API route) or an
    empty thread carrying only the video URL (human route — the
    comments are what Gemini will read, not what we hold). The item
    carries at most the first 50 comment texts plus the checklist.
    ``khabri_covered`` must be True for task-65 mining (Khabri
    already published this story — we mine only the gap they left);
    ``dormant_khabri_yt`` marks task-96 mining (orphaned demand under
    dormant Khabri YT videos). At least one of the two must be set —
    mining a video nobody covered is plain discovery, not gap mining,
    and belongs to the sweep, not to this batch.
    """
    if not khabri_covered and not dormant_khabri_yt:
        raise ValueError(
            "comment_gap_item refuses: neither khabri_covered nor "
            "dormant_khabri_yt is set — gap mining needs a covered or "
            "dormant-competitor video (SOP tasks 65/96), not open discovery.")
    comments = _thread_comments(thread)
    texts = [(c.text if hasattr(c, "text") else c.get("text") or "")
             for c in comments]
    texts = [t for t in texts if (t or "").strip()]
    url = (thread.post_url if hasattr(thread, "post_url")
           else thread.get("post_url") or "")
    video_id = (thread.post_id if hasattr(thread, "post_id")
                else thread.get("post_id") or "")
    if not texts and not url:
        raise ValueError(
            f"comment_gap_item refuses {video_id or '?'}: no comments "
            "and no source URL — an empty mining request is a defect.")
    kind_note = ("dormant-Khabri-YT orphaned demand (task 96)"
                 if dormant_khabri_yt else
                 f"{competitor} already covered this story (task 65)")
    item_id = f"gap-{video_id or 'unknown'}"
    lines = [
        f"COMMENT-GAP MINING — {kind_note}.",
        f"Video: {url or video_id}",
        f"Posted by: {(thread.creator_handle if hasattr(thread, 'creator_handle') else thread.get('creator_handle') or '(unknown)')}",
        f"Comments held here: {len(texts)} (first {min(len(texts), MAX_COMMENTS_PER_ITEM)} shown; "
        "if 0, open the URL in your own browser and read the first 50 "
        "comments there).",
        "",
        "WHAT TO CHECK IN THE FIRST 50 COMMENTS:",
    ]
    lines.extend(f"{n}. {step}" for n, step in enumerate(GAP_CHECKLIST, start=1))
    lines.append("")
    lines.append("Answer in plain text, one line per gap found, quoting the "
                 "comment's exact words. Do not guess — only report what "
                 "you can see in the comments.")
    return {
        "item_id": item_id,
        "kind": "comment_gap",
        "video_id": video_id,
        "creator_handle": (thread.creator_handle if hasattr(thread, "creator_handle")
                           else thread.get("creator_handle") or ""),
        "source_url": url,
        "khabri_covered": bool(khabri_covered),
        "dormant_khabri_yt": bool(dormant_khabri_yt),
        "comments": texts[:MAX_COMMENTS_PER_ITEM],
        "comment_count": len(texts),
        "text": "\n".join(lines),
    }


def build_gap_items(threads, *, khabri_covered_ids,
                    dormant_khabri_yt_ids=()) -> tuple[list[dict], list[dict]]:
    """Build gap-mining items for a list of threads.

    Returns ``(items, skipped)``. ``skipped`` entries are
    ``{"video_id": ..., "reason": ...}`` — every thread that is not
    mined is accounted for by name, never silently dropped. A thread
    is skipped when it is neither Khabri-covered nor dormant-Khabri-YT
    (not gap-mining territory), or when it has no comments AND no URL
    (nothing to point the human at).
    """
    covered = set(khabri_covered_ids or ())
    dormant = set(dormant_khabri_yt_ids or ())
    items, skipped = [], []
    for thread in threads or []:
        video_id = (thread.post_id if hasattr(thread, "post_id")
                    else thread.get("post_id") or "")
        is_covered = video_id in covered
        is_dormant = video_id in dormant
        if not is_covered and not is_dormant:
            skipped.append({
                "video_id": video_id,
                "reason": "NOT_GAP_TERRITORY: neither Khabri-covered "
                          "(task 65) nor dormant-Khabri-YT (task 96).",
            })
            continue
        try:
            items.append(comment_gap_item(
                thread, khabri_covered=is_covered,
                dormant_khabri_yt=is_dormant))
        except ValueError as exc:
            skipped.append({"video_id": video_id, "reason": str(exc)})
    return items, skipped


def chunk_gap_items(items: list[dict], size: int = MAX_BATCH_ITEMS
                    ) -> list[list[dict]]:
    """Split gap items into batches of at most ``size`` (default 5)."""
    if size < 1:
        raise ValueError(f"batch size must be >= 1, got {size}")
    if size > MAX_BATCH_ITEMS:
        raise ValueError(
            f"batch size must be <= {MAX_BATCH_ITEMS} (Gemini Web batching rule)")
    return [list(items[i:i + size]) for i in range(0, len(items), size)]


def gap_batch_markdown(batch_id: str, items: list[dict]) -> str:
    """Paste-ready text for Gemini Web (human copies it in by hand).

    Same shape as s08's ``batch_to_markdown`` for comment_gap items,
    plus the per-item checklist (already inside each item's ``text``).
    """
    lines = [f"# Gemini Web batch {batch_id} (comment_gap)", "",
             "Mine the first 50 comments of each video below for the gap "
             "Khabri 2.0 left (or the orphaned demand under dormant "
             "Khabri YT). Quote exact comment words. Do not guess.", ""]
    for number, item in enumerate(items, start=1):
        lines.append(f"## {number}. {item.get('item_id', '?')}")
        if item.get("source_url"):
            lines.append(f"Source: {item['source_url']}")
        if item.get("text"):
            lines.append(item["text"])
        for comment in item.get("comments", []):
            lines.append(f"- {comment}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def record_human_gap_reading(*, item_id: str, video_id: str, post_url: str,
                             summary: str, gaps: list[str],
                             submitted_by: str,
                             origin_note: str = "Gemini Web human reading "
                             "of public YouTube comments (first 50)",
                             quoted_comments: list[str] | None = None,
                             creator_handle: str = "") -> dict:
    """Record the human's answer to one gap-mining item.

    Returns ``{"finding": {...}, "thread": CommentThread | None}``.
    The finding carries ``evidence: "rumor"`` and
    ``origin: "gemini_web_human_reading"`` — a human summary is never
    a primary receipt and can never inflate a score. ``gaps`` must all
    be members of :data:`GAP_KINDS` (``"no_gap"`` when the human found
    nothing). ``quoted_comments``, when given, are stored as a
    CommentThread with ``source="manual_tip"`` (task 59 manual-only):
    second-hand quotes, not API-captured text — downstream detectors
    may read them only through the manual-input path, never as
    collected evidence.

    Provenance is mandatory: ``submitted_by`` and ``origin_note``
    must be non-empty (enforced via
    :func:`privacy.submit_manual_tip`, which raises
    :class:`privacy.PrivacyViolation` otherwise).
    """
    bad = [g for g in (gaps or []) if g not in GAP_KINDS]
    if bad:
        raise ValueError(
            f"unknown gap kind(s): {bad} — allowed: {sorted(GAP_KINDS)}")
    if not (summary or "").strip():
        raise ValueError("human gap reading requires a non-empty summary.")
    # Provenance gate (raises PrivacyViolation when unattributed).
    submit_manual_tip(
        tip_id=f"gap-{item_id}",
        text=summary,
        source_url=post_url,
        submitted_by=submitted_by,
        origin_note=origin_note,
    )
    finding = {
        "finding_id": f"gap-finding-{item_id}",
        "item_id": item_id,
        "video_id": video_id,
        "source_url": post_url,
        "creator_handle": creator_handle,
        "summary": summary,
        "gaps": list(gaps or []),
        "evidence": "rumor",
        "origin": "gemini_web_human_reading",
        "submitted_by": submitted_by,
        "verdict": "gap_found" if any(g != "no_gap" for g in (gaps or []))
                   else "no_gap",
    }
    thread = None
    if quoted_comments:
        comments = [
            Comment(
                comment_id=f"human-q{n}",
                platform="youtube",
                post_url=post_url,
                post_id=video_id,
                author_handle="",
                text=text,
                source="manual_tip",
            )
            for n, text in enumerate(quoted_comments, start=1)
            if (text or "").strip()
        ]
        thread = CommentThread(
            thread_id=f"human-gap-{video_id}",
            platform="youtube",
            post_url=post_url,
            post_id=video_id,
            creator_handle=creator_handle,
            comments=comments,
        )
    return {"finding": finding, "thread": thread}
