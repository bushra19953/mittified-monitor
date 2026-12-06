"""Tests for change_detection.py — task 8 (lightweight deltas only)."""

import json

from change_detection import ChangeDetector
from feeds import FeedItem


def _item(guid, ts=None, replies=None):
    return FeedItem(guid=guid, url=f"https://example.invalid/{guid}",
                    title=guid, published_at=ts, reply_count=replies)


def test_unseen_items_are_changes(tmp_path):
    det = ChangeDetector(str(tmp_path / "seen.json"))
    items = [_item("a", "2026-12-01T10:00:00+00:00", 1),
             _item("b", "2026-12-01T11:00:00+00:00", 0)]
    assert det.detect(items) == items


def test_unchanged_items_are_not_changes(tmp_path):
    det = ChangeDetector(str(tmp_path / "seen.json"))
    items = [_item("a", "2026-12-01T10:00:00+00:00", 1)]
    det.detect(items)
    det.update(items)
    assert det.detect(items) == []


def test_reply_count_growth_is_a_change(tmp_path):
    det = ChangeDetector(str(tmp_path / "seen.json"))
    det.update([_item("a", "2026-12-01T10:00:00+00:00", 1)])
    assert det.detect([_item("a", "2026-12-01T10:00:00+00:00", 5)]) != []
    assert det.detect([_item("a", "2026-12-01T10:00:00+00:00", 1)]) == []


def test_newer_timestamp_is_a_change(tmp_path):
    det = ChangeDetector(str(tmp_path / "seen.json"))
    det.update([_item("a", "2026-12-01T10:00:00+00:00", 1)])
    newer = _item("a", "2026-12-01T12:00:00+00:00", 1)
    assert det.detect([newer]) == [newer]


def test_state_persists_across_instances(tmp_path):
    path = str(tmp_path / "seen.json")
    det = ChangeDetector(path)
    det.update([_item("a", "2026-12-01T10:00:00+00:00", 1)])
    det2 = ChangeDetector(path)
    assert det2.seen_count == 1
    assert det2.detect([_item("a", "2026-12-01T10:00:00+00:00", 1)]) == []


def test_corrupt_state_file_starts_empty(tmp_path):
    path = tmp_path / "seen.json"
    path.write_text("{not json", encoding="utf-8")
    det = ChangeDetector(str(path))
    assert det.seen_count == 0
    assert det.detect([_item("a")]) != []


def test_state_file_is_plain_json(tmp_path):
    path = tmp_path / "seen.json"
    det = ChangeDetector(str(path))
    det.update([_item("a", "2026-12-01T10:00:00+00:00", 2)])
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["a"]["reply_count"] == 2
