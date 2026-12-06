"""Tests: task 96 gap mining. Fixture comments/videos only, no network."""

import json
import os

import pytest

from s10_learning.gap_mining import (
    GapVideo,
    build_gemini_batch,
    orphaned_demand,
    upload_gaps,
)

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _comments():
    with open(os.path.join(FIXTURES, "comments_khabri_yt.json"), encoding="utf-8") as f:
        return json.load(f)["comments"]


def test_orphaned_demand_finds_part2_requests():
    hits = orphaned_demand(_comments())
    phrases = {h["phrase"] for h in hits}
    assert "part 2" in phrases
    assert "please cover" in phrases
    assert "kab aayega" in phrases  # fixture spells it with double-a
    # Generic praise and skepticism are NOT demand.
    assert not any("great video" in h["comment"] for h in hits)
    assert not any("fake" in h["comment"] for h in hits)


def test_orphaned_demand_empty_input():
    assert orphaned_demand([]) == []
    assert orphaned_demand(None) == []


def test_upload_gaps_only_no_follow_up_old_enough():
    videos = [
        GapVideo("v1", "Khabri 2.0", "old no follow-up",
                 "2026-11-01T10:00:00+00:00", has_follow_up=False),
        GapVideo("v2", "Khabri 2.0", "followed up",
                 "2026-11-01T10:00:00+00:00", has_follow_up=True),
        GapVideo("v3", "Khabri YT", "too recent",
                 "2026-12-05T10:00:00+00:00", has_follow_up=False),
    ]
    gaps = upload_gaps(videos, gap_days=14)
    assert [v.video_id for v in gaps] == ["v1"]


def test_gemini_batch_chunks_at_five():
    items = list(range(12))
    batches = build_gemini_batch(items)
    assert [len(b["items"]) for b in batches] == [5, 5, 2]
    assert batches[0]["batch_id"] == "gap-1"
    assert "Gemini Web" in batches[0]["instruction"]


def test_gemini_batch_rejects_oversize():
    with pytest.raises(ValueError):
        build_gemini_batch([1, 2, 3], batch_size=6)


def test_gemini_batch_empty():
    assert build_gemini_batch([]) == []


def test_orphaned_demand_finds_song_name_requests():
    """Task 96: 'song name?' is real orphaned demand — 5 of the 200
    recorded Khabri 2.0 comments in the live store ask for the song
    name and never get an answer."""
    hits = orphaned_demand(
        ["song name?", "outro song name?", "last song name?",
         "great video", "song name at end ?"])
    assert len(hits) == 4
    assert all(h["phrase"] == "song name" for h in hits)
