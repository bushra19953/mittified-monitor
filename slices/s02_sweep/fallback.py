"""Task 12 — clean fallback to public mirrors / manual bookmark queue.

When a free tier hits a temporary rate cap (or a layout break / blank
response), the sweep must not halt: it falls back to a configured public
mirror for that surface, and when no mirror exists it queues the item for
human-assisted bookmarking instead of retrying into a flag.

A login wall is never bypassed (SOP tasks 4, 12): it drops the surface
for this pass and enqueues a bookmark so a human can check it later.
The bookmark queue is append-only JSONL (core store); resolving an item
appends a resolution record, never rewrites history.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from mittified_monitor.core.models import utcnow
from mittified_monitor.core.store import JsonlStore

# Signals the sweep runner reports per surface (task 9 circuit-breaker family).
RATE_CAP_SIGNALS = {"rate_cap", "captcha", "blank_response"}
MIRRORABLE_SIGNALS = RATE_CAP_SIGNALS | {"layout_break"}


@dataclass
class FallbackAction:
    """What the sweep should do instead of polling the surface directly."""

    kind: str  # "mirror" | "bookmark" | "drop"
    target: str = ""  # mirror URL, or bookmarked URL
    reason: str = ""


class FallbackResolver:
    """Decides mirror vs bookmark vs drop for one surface failure."""

    def __init__(self, mirrors: dict[str, list[str]] | None = None):
        # surface -> ordered public mirror URLs (RSS, embeds, public search)
        self.mirrors = mirrors or {}

    def resolve(self, surface: str, signal: str, url: str = "") -> FallbackAction:
        if signal == "login_wall":
            # Never bypass. Drop the surface this pass; a human checks later.
            return FallbackAction(
                kind="bookmark",
                target=url,
                reason=f"{surface}: login wall — dropped, queued for human check",
            )
        if signal in MIRRORABLE_SIGNALS:
            for mirror in self.mirrors.get(surface, []):
                return FallbackAction(
                    kind="mirror",
                    target=mirror,
                    reason=f"{surface}: {signal} — falling back to public mirror",
                )
            return FallbackAction(
                kind="bookmark",
                target=url,
                reason=f"{surface}: {signal} — no mirror configured, queued",
            )
        return FallbackAction(
            kind="drop",
            target=url,
            reason=f"{surface}: unknown signal {signal!r} — dropped, no retry",
        )


class BookmarkQueue:
    """Manual bookmark queue: human-assisted checks (SOP tasks 4, 12)."""

    def __init__(self, base: str | None = None):
        self._store = JsonlStore("bookmark_queue", base)

    def enqueue(self, url: str, handle: str, surface: str, reason: str,
                now: str | None = None) -> dict:
        # Stable id (same hash() salt trap as rss.py had): sha256 so the
        # same enqueue resolves to the same item_id in any process.
        key = f"{url}|{handle}|{now or ''}"
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        item = {
            "type": "bookmark",
            "item_id": f"bm-{int(digest[:10], 16) % 10**8:08d}",
            "url": url,
            "handle": handle,
            "surface": surface,
            "reason": reason,
            "enqueued_at": now or utcnow(),
            "status": "open",
        }
        self._store.append(item)
        return item

    def open_items(self) -> list[dict]:
        """Bookmarks not yet resolved (resolutions are appended records)."""
        resolved = set()
        queued: dict[str, dict] = {}
        for rec in self._store.read_all():
            if rec.get("type") == "resolution":
                resolved.add(rec.get("item_id", ""))
            elif rec.get("type") == "bookmark":
                queued[rec["item_id"]] = rec
        return [item for item_id, item in queued.items()
                if item_id not in resolved]

    def resolve(self, item_id: str, note: str = "",
                now: str | None = None) -> None:
        self._store.append({
            "type": "resolution",
            "item_id": item_id,
            "note": note,
            "resolved_at": now or utcnow(),
        })
