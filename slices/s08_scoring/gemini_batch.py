"""Gemini Web batch exporter (SOP task 78).

Gemini Web does 100% of the smart reading — and it is HUMAN-side. This
module never calls any AI API, paid or free, and performs no network I/O.
It only prepares small, paste-ready batches the operator copies into
Gemini Web by hand:

  - 1D transcription batches (packet text / clip references)
  - comment-gap mining batches (first-50-comment samples)

Rules enforced here:
  - at most 5 items per batch (``MAX_BATCH_ITEMS``);
  - zero OCR: items carry text already captured by collectors, never
    image-derived text;
  - every item must carry text or a source URL (an empty item is refused).
  - "bookmark" batches are the human-side loop for login-walled
    surfaces (SOP tasks 4, 12, 78): a bookmark carries no captured text
    — the text IS the reading request (surface, URL, handle, reason,
    and what to check), because only the human's own browser can see
    the post. A bookmark item is never presented as captured content.

Output is a JSON file plus a human-readable Markdown file with the same
content, written under the caller's data dir.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from mittified_monitor.core.models import utcnow

MAX_BATCH_ITEMS = 5


@dataclass
class GeminiBatch:
    batch_id: str
    kind: str  # "transcription" | "comment_gap" | "bookmark"
    items: list = field(default_factory=list)
    created_at: str = ""

    def to_dict(self) -> dict:
        return {
            "batch_id": self.batch_id,
            "kind": self.kind,
            "created_at": self.created_at,
            "items": self.items,
        }


#: What the human should check on a bookmarked post, per surface.
#: Generic fallback covers any surface not listed.
BOOKMARK_CHECKLIST: dict[str, list[str]] = {
    "x": [
        "Read the post text in full — quote it back word for word.",
        "Check the replies and quote posts: has the other side replied?",
        "Note the post date/time and like/repost counts.",
    ],
    "instagram": [
        "Read the caption in full — quote it back word for word.",
        "If it is a reel, say what is shown and said in it.",
        "Skim the top comments: what are people claiming, and is anyone "
        "posting proof (screenshots, links)?",
        "Note the post date and like/comment counts.",
    ],
    "facebook": [
        "Read the post text in full — quote it back word for word.",
        "If it is a video/reel, say what is shown and said in it.",
        "Skim the top comments and share count: what are people claiming?",
        "Note the post date and reaction counts.",
    ],
}
BOOKMARK_CHECKLIST_GENERIC: list[str] = [
    "Read the post in full — quote it back word for word.",
    "Note who posted it, when, and what claim or drama it is about.",
    "List any receipts inside it (screenshots, clips, links, documents).",
    "Has the other side replied anywhere? Say where, or say no reply found.",
]


def bookmark_item(bookmark: dict) -> dict:
    """One bookmark reading request for Gemini Web (human-side, task 78).

    ``bookmark`` is one open row from the s02 bookmark queue
    (``item_id``, ``url``, ``handle``, ``surface``, ``reason``). The
    returned item carries NO captured post text — code never saw the
    post (login wall). Its ``text`` is the reading request: surface,
    handle, reason, and a per-surface checklist of what the human
    should check in their own browser. ``source_url`` is the bookmarked
    URL verbatim, so the human opens exactly the post that was queued.
    """
    url = (bookmark.get("url") or "").strip()
    if not url:
        raise ValueError(
            f"bookmark {bookmark.get('item_id', '?')!r} has no URL to read")
    item_id = bookmark.get("item_id") or url
    surface = (bookmark.get("surface") or "").strip().lower()
    handle = (bookmark.get("handle") or "").strip() or "(unknown handle)"
    reason = (bookmark.get("reason") or "").strip() or "(no reason given)"
    checks = BOOKMARK_CHECKLIST.get(surface, BOOKMARK_CHECKLIST_GENERIC)
    lines = [
        f"BOOKMARKED POST — {surface.upper()} (login-walled surface: "
        "no collector could read this, a human must open it)",
        f"Posted by: {handle}",
        f"URL: {url}",
        f"Why it was queued: {reason}",
        "",
        "WHAT TO CHECK (open the URL in your own browser, then answer):",
    ]
    lines.extend(f"{n}. {step}" for n, step in enumerate(checks, start=1))
    lines.extend([
        "",
        "Answer in plain text: what the post says, who is involved, when "
        "it was posted, and whether it is a real new development, a "
        "recycled clip, or nothing. Do not guess — say what you saw.",
    ])
    return {
        "item_id": item_id,
        "kind": "bookmark",
        "text": "\n".join(lines),
        "source_url": url,
        "surface": surface,
        "handle": handle,
        "reason": reason,
    }


def transcript_item(item_id: str, text: str, source_url: str = "") -> dict:
    """One 1D transcription item (text already captured; zero OCR)."""
    return {
        "item_id": item_id,
        "kind": "transcript",
        "text": text or "",
        "source_url": source_url or "",
    }


def comment_gap_item(
    item_id: str, comments: list[str], source_url: str = ""
) -> dict:
    """One comment-gap mining item: at most the first 50 comments."""
    return {
        "item_id": item_id,
        "kind": "comment_gap",
        "comments": list(comments)[:50],
        "source_url": source_url or "",
    }


def _validate_item(item: dict) -> None:
    text = (item.get("text") or "").strip()
    comments = item.get("comments") or item.get("khabri_comments") or []
    url = (item.get("source_url") or "").strip()
    if not text and not comments and not url:
        raise ValueError(
            f"batch item {item.get('item_id', '?')!r} has no text, comments, or source_url"
        )


def chunk_items(items: list[dict], size: int = MAX_BATCH_ITEMS) -> list[list[dict]]:
    """Split items into batches of at most ``size`` (default 5)."""
    if size < 1:
        raise ValueError(f"batch size must be >= 1, got {size}")
    if size > MAX_BATCH_ITEMS:
        raise ValueError(
            f"batch size must be <= {MAX_BATCH_ITEMS} (Gemini Web batching rule)"
        )
    return [list(items[i : i + size]) for i in range(0, len(items), size)]


def build_batches(
    items: list[dict], kind: str, batch_prefix: str = "gemini"
) -> list[GeminiBatch]:
    """Validate and chunk items into <= 5-item Gemini Web batches."""
    if kind not in ("transcription", "comment_gap", "bookmark", "story"):
        raise ValueError(f"unknown batch kind: {kind!r}")
    for item in items:
        _validate_item(item)
    batches = []
    for index, chunk in enumerate(chunk_items(items), start=1):
        batches.append(
            GeminiBatch(
                batch_id=f"{batch_prefix}-{kind}-{index:03d}",
                kind=kind,
                items=chunk,
                created_at=utcnow(),
            )
        )
    return batches


def batch_to_markdown(batch: GeminiBatch) -> str:
    """Paste-ready text for Gemini Web (human copies it in by hand)."""
    lines = [f"# Gemini Web batch {batch.batch_id} ({batch.kind})", ""]
    for number, item in enumerate(batch.items, start=1):
        lines.append(f"## {number}. {item.get('item_id', '?')}")
        if item.get("source_url"):
            lines.append(f"Source: {item['source_url']}")
        if item.get("text"):
            lines.append(item["text"])
        for comment in item.get("comments", []):
            lines.append(f"- {comment}")
        # Story items (gemini_export): structured Khabri 2.0 comments,
        # ranked by likes, with unanswered proof/clip gaps flagged.
        for comment in item.get("khabri_comments", []):
            gap = ""
            if comment.get("is_gap") and comment.get("answered") is False:
                gap = " [UNANSWERED proof/clip GAP]"
            elif comment.get("is_gap"):
                gap = " [proof/clip gap]"
            lines.append(
                f"- [{comment.get('likes', 0)} likes] "
                f"{comment.get('author', '')}: {comment.get('text', '')}"
                f"{gap} (packet {comment.get('packet_id', '?')})"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_batch(batch: GeminiBatch, base_dir: str | Path) -> dict:
    """Write ``<batch_id>.json`` + ``<batch_id>.md``. Returns the paths."""
    base = Path(base_dir)
    base.mkdir(parents=True, exist_ok=True)
    json_path = base / f"{batch.batch_id}.json"
    md_path = base / f"{batch.batch_id}.md"
    json_path.write_text(
        json.dumps(batch.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md_path.write_text(batch_to_markdown(batch), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(md_path)}
