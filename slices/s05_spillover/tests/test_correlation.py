"""Tests for correlation.py — SOP tasks 44, 57, deep layer.

Fixtures only, no network, no real handles. The dates are fictional;
the two cases that matter are the clock (published, not captured) and
the strict span (a slow drumbeat is not a convergence).
"""

import os
import sys

from mittified_monitor.core.models import AssetPacket
from s05_spillover.correlation import (
    attach_news_pairs,
    find_correlated_stories,
    write_correlated_stories,
)

ROSTER = ["Ducky Bhai", "Rajab Butt", "YouTube"]


def _packet(packet_id, text, handle, platform, published, captured="2026-12-06T01:31:25+00:00"):
    return AssetPacket(
        packet_id=packet_id,
        source_url=f"https://example.invalid/{packet_id}",
        captured_at=captured,
        creator_handle=handle,
        platform=platform,
        kind="post",
        text=text,
        metrics={"published": published} if published else {},
    )


def test_correlated_story_needs_two_surfaces_within_twelve_hours():
    packets = [
        _packet("y1", "Ducky Bhai responds", "KHABRI 2.0", "youtube",
                "2026-12-01T10:00:00+00:00"),
        _packet("n1", "Ducky Bhai in the news", "Dawn", "news",
                "2026-12-01T18:00:00+00:00"),
        _packet("p1", "Ducky Bhai on the podcast", "The Pakistan Experience",
                "podcasts", "2026-12-01T20:00:00+00:00"),
    ]
    stories, coverage = find_correlated_stories(packets, ROSTER)
    assert len(stories) == 1
    story = stories[0]
    assert story.entities == ["Ducky Bhai"]
    assert set(story.surfaces) == {"youtube", "news", "podcasts"}
    assert story.surfaces["news"]["count"] == 1
    assert story.span_hours == 10.0
    assert story.origin_platform == "youtube"
    assert story.first_seen_at == "2026-12-01T10:00:00+00:00"
    assert coverage["stories"] == 1


def test_slow_drumbeat_is_not_a_convergence():
    # Same entity, same two surfaces, but spread over 8 days: the
    # chained-gap bug would call this one story; the strict span must
    # not. Each packet lands alone in its own 12h window.
    packets = [
        _packet("n1", "Rajab Butt case update", "Dawn", "news",
                "2026-10-13T19:52:48+00:00"),
        _packet("y1", "Rajab Butt video", "Mitti Fied", "youtube",
                "2026-10-16T10:00:00+00:00"),
        _packet("n2", "Rajab Butt case update two", "Dawn", "news",
                "2026-10-21T07:00:00+00:00"),
    ]
    stories, coverage = find_correlated_stories(packets, ROSTER)
    assert stories == []
    assert coverage["single_surface_windows"] == 0  # no window had >= 2 packets


def test_capture_time_is_not_the_clock():
    # All three captured in the same 17-minute sweep, published months
    # apart on two surfaces: capture-time grouping would call this a
    # spillover; published-time grouping must not.
    packets = [
        _packet("y1", "Ducky Bhai clip", "Mitti Fied", "youtube",
                "2026-06-11T11:26:36+00:00",
                captured="2026-12-06T01:31:25+00:00"),
        _packet("n1", "Ducky Bhai news", "Dawn", "news",
                "2026-02-09T08:00:00+00:00",
                captured="2026-12-06T01:48:02+00:00"),
    ]
    stories, _ = find_correlated_stories(packets, ROSTER)
    assert stories == []


def test_seventy_two_hour_window_finds_the_drumbeat_burst():
    # The same three packets DO correlate inside a 72h news window when
    # two of them fall within 72h of each other.
    packets = [
        _packet("n1", "Rajab Butt case update", "Dawn", "news",
                "2026-10-13T19:52:48+00:00"),
        _packet("y1", "Rajab Butt video", "Mitti Fied", "youtube",
                "2026-10-16T10:00:00+00:00"),
        _packet("n2", "Rajab Butt case update two", "Dawn", "news",
                "2026-10-21T07:00:00+00:00"),
    ]
    stories, _ = find_correlated_stories(packets, ROSTER, window_hours=72.0)
    assert len(stories) == 1
    assert set(stories[0].surfaces) == {"news", "youtube"}
    # 2026-10-13 19:52:48 -> 2026-10-16 10:00:00 = 62h 07m 12s.
    assert stories[0].span_hours == 62.12


def test_generic_platform_name_is_not_an_entity():
    # "YouTube" is in the roster as a junk node; 147 live packets mention
    # it. It must never produce a correlated story.
    packets = [
        _packet("y1", "YouTube roundup", "Mitti Fied", "youtube",
                "2026-12-01T10:00:00+00:00"),
        _packet("n1", "YouTube in the news", "Dawn", "news",
                "2026-12-01T11:00:00+00:00"),
    ]
    stories, coverage = find_correlated_stories(packets, ROSTER)
    assert stories == []
    assert coverage["entities_matched"] == 0


def test_undated_packets_are_counted_not_guessed():
    packets = [
        _packet("y1", "Ducky Bhai responds", "KHABRI 2.0", "youtube",
                "2026-12-01T10:00:00+00:00"),
        _packet("n1", "Ducky Bhai in the news", "Dawn", "news", ""),
    ]
    stories, coverage = find_correlated_stories(packets, ROSTER)
    assert stories == []
    assert coverage["undated_packets"] == 1
    assert coverage["dated_packets"] == 1


def test_attach_news_pairs_counts_creator_news_pairs_inside_story():
    packets = [
        _packet("y1", "Ducky Bhai responds", "KHABRI 2.0", "youtube",
                "2026-12-01T10:00:00+00:00"),
        _packet("n1", "Ducky Bhai in the news", "Dawn", "news",
                "2026-12-01T18:00:00+00:00"),
    ]
    stories, _ = find_correlated_stories(packets, ROSTER)
    assert len(stories) == 1
    attach_news_pairs(stories, packets, ROSTER)
    assert stories[0].news_pairs == 1


def test_write_correlated_stories_round_trips(tmp_path):
    packets = [
        _packet("y1", "Ducky Bhai responds", "KHABRI 2.0", "youtube",
                "2026-12-01T10:00:00+00:00"),
        _packet("n1", "Ducky Bhai in the news", "Dawn", "news",
                "2026-12-01T18:00:00+00:00"),
    ]
    stories, _ = find_correlated_stories(packets, ROSTER)
    path = write_correlated_stories(stories, str(tmp_path / "corr.jsonl"))
    assert os.path.exists(path)
    import json

    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    assert len(rows) == 1
    assert rows[0]["entities"] == ["Ducky Bhai"]
    assert rows[0]["surfaces"]["news"]["count"] == 1
    assert rows[0]["packet_ids"] == ["y1", "n1"]
