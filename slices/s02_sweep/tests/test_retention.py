"""Task 15 tests — retention pruning of clip caches."""

import json
import os
from datetime import datetime, timezone

from retention import prune_clip_cache

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _manifest(cache_dir, entries):
    with open(os.path.join(cache_dir, "manifest.jsonl"), "w",
              encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry) + "\n")


def _touch(cache_dir, name):
    path = os.path.join(cache_dir, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write("clip bytes")
    return path


def test_prunes_old_rejected_and_published(tmp_path):
    cache = tmp_path / "clips"
    cache.mkdir()
    _touch(str(cache), "old_rejected.mp4")
    _touch(str(cache), "old_published.mp4")
    _touch(str(cache), "old_active.mp4")
    _touch(str(cache), "old_raw.mp4")
    _touch(str(cache), "new_rejected.mp4")
    _manifest(str(cache), [
        {"file": "old_rejected.mp4", "kind": "cache",
         "story_status": "rejected", "created_at": "2026-10-01T00:00:00+00:00"},
        {"file": "old_published.mp4", "kind": "cache",
         "story_status": "published", "created_at": "2026-10-01T00:00:00+00:00"},
        {"file": "old_active.mp4", "kind": "cache",
         "story_status": "active", "created_at": "2026-10-01T00:00:00+00:00"},
        {"file": "old_raw.mp4", "kind": "raw_backup",
         "story_status": "rejected", "created_at": "2026-10-01T00:00:00+00:00"},
        {"file": "new_rejected.mp4", "kind": "cache",
         "story_status": "rejected", "created_at": "2026-11-25T00:00:00+00:00"},
    ])
    result = prune_clip_cache(str(cache), retention_days=30, now=NOW)
    assert sorted(result["deleted"]) == ["old_published.mp4",
                                         "old_rejected.mp4"]
    assert result["skipped_raw_backup"] == 1
    assert not os.path.exists(cache / "old_rejected.mp4")
    assert not os.path.exists(cache / "old_published.mp4")
    assert os.path.exists(cache / "old_active.mp4")
    assert os.path.exists(cache / "old_raw.mp4")
    assert os.path.exists(cache / "new_rejected.mp4")


def test_dry_run_deletes_nothing(tmp_path):
    cache = tmp_path / "clips"
    cache.mkdir()
    _touch(str(cache), "old_rejected.mp4")
    _manifest(str(cache), [
        {"file": "old_rejected.mp4", "kind": "cache",
         "story_status": "rejected", "created_at": "2026-10-01T00:00:00+00:00"},
    ])
    result = prune_clip_cache(str(cache), retention_days=30, now=NOW,
                              dry_run=True)
    assert result["deleted"] == ["old_rejected.mp4"]
    assert os.path.exists(cache / "old_rejected.mp4")


def test_missing_manifest_is_noop(tmp_path):
    result = prune_clip_cache(str(tmp_path), retention_days=30, now=NOW)
    assert result == {"deleted": [], "kept": 0, "skipped_raw_backup": 0,
                      "skipped_unclassified": 0}


def test_unclassified_entries_are_never_deleted(tmp_path):
    cache = tmp_path / "clips"
    cache.mkdir()
    _touch(str(cache), "mystery.mp4")
    _manifest(str(cache), [
        {"file": "mystery.mp4", "kind": "unknown",
         "story_status": "rejected", "created_at": "2026-01-01T00:00:00+00:00"},
    ])
    result = prune_clip_cache(str(cache), retention_days=30, now=NOW)
    assert result["deleted"] == []
    assert result["skipped_unclassified"] == 1
    assert os.path.exists(cache / "mystery.mp4")
