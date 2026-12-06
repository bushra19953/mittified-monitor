"""Lightweight change detection — SOP task 8.

Compare ONLY lightweight signals: item GUID, publish timestamp, and public
reply count. No full-page fetch, no content download. Anything new, newer,
or with a grown reply count is a change; everything else is ignored so
Gemini Web only ever sees deltas.
"""

from __future__ import annotations

import json
import os
from datetime import datetime

from feeds import FeedItem


def _parse_ts(raw: str | None):
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


class ChangeDetector:
    """Seen-state keyed by GUID; state is one flat JSON file."""

    def __init__(self, state_path: str):
        self.state_path = state_path
        self._seen: dict[str, dict] = self._load()

    def _load(self) -> dict[str, dict]:
        if not os.path.exists(self.state_path):
            return {}
        try:
            with open(self.state_path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (json.JSONDecodeError, OSError):
            return {}  # corrupt state starts empty; never crashes a sweep

    def _save(self) -> None:
        parent = os.path.dirname(self.state_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(self._seen, f, ensure_ascii=False, indent=1, sort_keys=True)

    def detect(self, items: list[FeedItem]) -> list[FeedItem]:
        """Return only items that are new, newer, or have grown reply counts."""
        changed: list[FeedItem] = []
        for item in items:
            prev = self._seen.get(item.guid)
            if prev is None:
                changed.append(item)
                continue
            new_ts = _parse_ts(item.published_at)
            old_ts = _parse_ts(prev.get("published_at"))
            if new_ts is not None and old_ts is not None and new_ts > old_ts:
                changed.append(item)
                continue
            if new_ts is not None and old_ts is None:
                changed.append(item)
                continue
            new_rc = item.reply_count
            old_rc = prev.get("reply_count")
            if (
                isinstance(new_rc, int)
                and isinstance(old_rc, int)
                and new_rc > old_rc
            ):
                changed.append(item)
        return changed

    def update(self, items: list[FeedItem]) -> None:
        """Record the current lightweight snapshot, then persist it."""
        for item in items:
            self._seen[item.guid] = {
                "published_at": item.published_at,
                "reply_count": item.reply_count,
            }
        self._save()

    @property
    def seen_count(self) -> int:
        return len(self._seen)
