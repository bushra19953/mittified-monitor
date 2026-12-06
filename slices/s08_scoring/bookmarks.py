"""Read the s02 manual bookmark queue from s08 (SOP tasks 12, 78).

The queue itself lives in s02 (``s02_sweep.fallback.BookmarkQueue``,
append-only ``bookmark_queue.jsonl``). This module is the s08-side
reader so the scoring stage can export open bookmarks as Gemini Web
batches and the findings recorder can resolve them — without s08
owning the queue.

Import order: the s02 package is importable whenever the slices dir is
on sys.path (the pipeline entry point and the s08 test conftest both
do this). If it is not importable in some other embedding, the same
open/resolved semantics are reproduced by a direct store read — the
queue file is the ground truth either way, never an in-memory guess.
"""

from __future__ import annotations

from mittified_monitor.core.models import utcnow
from mittified_monitor.core.store import JsonlStore


def _queue_via_s02(base: str | None):
    """BookmarkQueue instance, or None when s02 is not importable."""
    try:
        from s02_sweep.fallback import BookmarkQueue
    except ImportError:
        return None
    return BookmarkQueue(base=base)


def _open_from_store(base: str | None) -> list[dict]:
    """Open bookmarks, read straight from the store (fallback path)."""
    resolved: set[str] = set()
    queued: dict[str, dict] = {}
    for rec in JsonlStore("bookmark_queue", base=base).read_all():
        if not isinstance(rec, dict):
            continue
        if rec.get("type") == "resolution":
            resolved.add(rec.get("item_id", ""))
        elif rec.get("type") == "bookmark" and rec.get("item_id"):
            queued[rec["item_id"]] = rec
    return [item for item_id, item in queued.items()
            if item_id not in resolved]


def open_bookmarks(base: str | None = None) -> list[dict]:
    """Open (unresolved) bookmarks, oldest first."""
    queue = _queue_via_s02(base)
    if queue is not None:
        return queue.open_items()
    return _open_from_store(base)


def resolve_bookmark(base: str | None, item_id: str, note: str = "") -> None:
    """Append a resolution record for one bookmark (never rewrites)."""
    queue = _queue_via_s02(base)
    if queue is not None:
        queue.resolve(item_id, note=note)
        return
    JsonlStore("bookmark_queue", base=base).append({
        "type": "resolution",
        "item_id": item_id,
        "note": note,
        "resolved_at": utcnow(),
    })
