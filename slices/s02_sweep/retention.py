"""Task 15 — auto-prune raw clip caches on a fixed retention window.

Clip caches of *rejected* or *published* stories are deleted once they
are older than ``retention_days`` so local disk never fills up. Untouched
raw backups (task 20, kind ``raw_backup``) are NEVER pruned by this
module — they are the verification originals.

The cache directory holds a ``manifest.jsonl``; each line records one
file: ``{"file", "kind": "cache"|"raw_backup",
"story_status": "active"|"rejected"|"published", "created_at": ISO}``.
Files missing from the manifest are left alone (never delete what we
cannot classify).
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

PRUNABLE_STATUSES = {"rejected", "published"}


def _parse_ts(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def prune_clip_cache(cache_dir: str, retention_days: int,
                     now: datetime | None = None,
                     dry_run: bool = False) -> dict:
    """Prune stale clip caches. Returns a summary dict.

    ``{"deleted": [names], "kept": n, "skipped_raw_backup": n,
      "skipped_unclassified": n}``
    """
    now = now or datetime.now(timezone.utc)
    manifest_path = os.path.join(cache_dir, "manifest.jsonl")
    deleted: list[str] = []
    kept = 0
    skipped_raw = 0
    skipped_unclassified = 0
    if not os.path.exists(manifest_path):
        return {"deleted": deleted, "kept": kept,
                "skipped_raw_backup": skipped_raw,
                "skipped_unclassified": skipped_unclassified}
    with open(manifest_path, encoding="utf-8") as f:
        entries = [json.loads(line) for line in f if line.strip()]
    for entry in entries:
        name = entry.get("file", "")
        path = os.path.join(cache_dir, name)
        if entry.get("kind") == "raw_backup":
            skipped_raw += 1
            continue
        if entry.get("kind") != "cache":
            skipped_unclassified += 1
            continue
        created = _parse_ts(entry.get("created_at", ""))
        if created is None:
            skipped_unclassified += 1
            continue
        age_days = (now - created).days
        if entry.get("story_status") in PRUNABLE_STATUSES \
                and age_days > retention_days:
            if not dry_run and os.path.exists(path):
                os.remove(path)
            deleted.append(name)
        else:
            kept += 1
    return {"deleted": deleted, "kept": kept,
            "skipped_raw_backup": skipped_raw,
            "skipped_unclassified": skipped_unclassified}
