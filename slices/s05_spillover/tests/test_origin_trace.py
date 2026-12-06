"""Tests for task 45 — origin tracing + first-break ledger."""

import os
import tempfile
from datetime import datetime, timedelta, timezone

from s05_spillover.tests.helpers import ROSTER, load_packets
from s05_spillover.origin_trace import (
    first_break_ranking,
    load_ledger,
    record_first_break,
    save_ledger,
    trace_origin,
)
from s05_spillover.textutil import to_iso


def test_trace_finds_earliest_spark_on_facebook():
    packets = load_packets("feed_packets.json")
    trace = trace_origin("story-alpha-gamma", packets, ROSTER)
    assert trace.spark_packet_id == "pkt-fb-001"
    assert trace.spark_platform == "facebook"
    assert trace.spark_at == "2026-12-05T07:30:00+00:00"
    assert trace.confidence == 1.0  # early-break surface
    assert trace.packet_count == 8


def test_trace_confidence_lower_when_spark_is_youtube():
    packets = [p for p in load_packets("feed_packets.json") if p.platform == "youtube"]
    trace = trace_origin("story-yt-only", packets, ROSTER)
    assert trace.spark_platform == "youtube"
    assert trace.confidence == 0.7
    assert trace.packet_count == 2  # yt-001 matches; yt-002 (cooking) does not


def test_trace_no_match_is_zero_confidence():
    packets = load_packets("feed_packets.json")
    trace = trace_origin("story-none", packets, ["Nobody Here"])
    assert trace.confidence == 0.0
    assert trace.spark_packet_id == ""
    assert trace.packet_count == 0


def test_ledger_roundtrip_and_dedupe():
    ledger = record_first_break([], "instagram", "story-1", "2026-12-05T08:00:00+00:00")
    ledger = record_first_break(ledger, "instagram", "story-1", "2026-12-05T08:00:00+00:00")
    assert len(ledger) == 1  # identical entry is not duplicated
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "ledger.json")
        save_ledger(path, ledger)
        assert load_ledger(path) == ledger
        assert load_ledger(os.path.join(d, "missing.json")) == []
        with open(path, "w", encoding="utf-8") as f:
            f.write("{broken")
        assert load_ledger(path) == []


def test_first_break_ranking_counts_recent_only():
    now = datetime.now(timezone.utc)
    recent = to_iso(now - timedelta(hours=2))
    old = to_iso(now - timedelta(days=40))
    ledger = [
        {"platform": "instagram", "story_id": "s1", "at": recent},
        {"platform": "instagram", "story_id": "s2", "at": recent},
        {"platform": "x", "story_id": "s3", "at": recent},
        {"platform": "instagram", "story_id": "s0", "at": old},  # outside 30d window
    ]
    ranking = first_break_ranking(ledger, window_days=30)
    assert ranking["counts"] == {"instagram": 2, "x": 1}
    assert ranking["first_break_leader"] == "instagram"


def test_first_break_ranking_empty_ledger():
    assert first_break_ranking([])["first_break_leader"] == ""
