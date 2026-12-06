"""Tests for task 44 — cross-habitat spillover detection."""

from s05_spillover.tests.helpers import ROSTER, load_packets
from s05_spillover.spillover import detect_spillover, is_spillover


def test_spillover_detected_across_five_surfaces():
    packets = load_packets("feed_packets.json")
    events = detect_spillover(packets, ROSTER)
    assert len(events) == 1
    event = events[0]
    assert event.entities == sorted(ROSTER)
    assert event.origin_platform == "facebook"  # earliest packet, 07:30
    assert event.origin_at == "2026-12-05T07:30:00+00:00"
    assert set(event.surfaces) == {"facebook", "x", "tiktok", "instagram", "youtube"}
    assert len(event.packet_ids) == 8  # the cooking-show packet is not part of it
    assert is_spillover(event)


def test_no_spillover_when_single_surface():
    packets = [p for p in load_packets("feed_packets.json") if p.platform == "youtube"]
    assert detect_spillover(packets, ROSTER) == []


def test_no_roster_means_no_guessed_incidents():
    packets = load_packets("feed_packets.json")
    assert detect_spillover(packets, []) == []


def test_burst_split_creates_separate_events():
    packets = load_packets("feed_packets.json")
    # Push the YouTube breakdown a day later: a second flare-up, not the same burst.
    late = [p for p in packets if p.packet_id == "pkt-yt-001"][0]
    late = type(late)(**{**late.__dict__, "captured_at": "2026-12-06T10:00:00+00:00"})
    packets = [p if p.packet_id != "pkt-yt-001" else late for p in packets]
    events = detect_spillover(packets, ROSTER, window_hours=12.0)
    assert len(events) == 1  # first burst still spills; the lone late packet does not
    assert events[0].origin_platform == "facebook"


def test_is_spillover_threshold():
    packets = load_packets("feed_packets.json")
    event = detect_spillover(packets, ROSTER)[0]
    assert is_spillover(event, min_surfaces=5) is True
    assert is_spillover(event, min_surfaces=6) is False
