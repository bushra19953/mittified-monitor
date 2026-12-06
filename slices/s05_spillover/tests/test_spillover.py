"""Tests for task 44 — cross-habitat spillover detection."""

from mittified_monitor.core.models import AssetPacket

from s05_spillover.tests.helpers import ROSTER, load_packets
from s05_spillover.spillover import detect_spillover, is_spillover


def _packet(packet_id, platform, published, captured="2026-12-06T01:31:25+00:00"):
    return AssetPacket(
        packet_id=packet_id,
        source_url=f"https://example.invalid/{packet_id}",
        captured_at=captured,
        creator_handle="creator_alpha",
        platform=platform,
        kind="post",
        text="Creator Alpha vs Rival Gamma breakdown",
        metrics={"published": published} if published else {},
    )


def test_months_apart_same_entity_is_not_one_burst():
    # All four captured in the same sweep, published months apart on the
    # same two surfaces: the capture clock flattened this into one burst;
    # the publish clock must split it into two flare-ups.
    packets = [
        _packet("fb-jan", "facebook", "2026-01-05T08:00:00+00:00"),
        _packet("yt-jan", "youtube", "2026-01-05T10:00:00+00:00"),
        _packet("fb-sep", "facebook", "2026-09-09T08:00:00+00:00"),
        _packet("yt-sep", "youtube", "2026-09-09T11:00:00+00:00"),
    ]
    events = detect_spillover(packets, ROSTER)
    assert len(events) == 2
    assert [len(e.packet_ids) for e in events] == [2, 2]
    assert events[0].first_seen_at == "2026-01-05T08:00:00+00:00"
    assert events[0].last_seen_at == "2026-01-05T10:00:00+00:00"
    assert events[1].first_seen_at == "2026-09-09T08:00:00+00:00"
    assert events[1].origin_platform == "facebook"


def test_same_day_burst_detects_on_publish_clock_despite_capture_gap():
    # Genuine same-day burst, captured days apart (backfill): published
    # within hours on two surfaces must still spill.
    packets = [
        _packet("fb-1", "facebook", "2026-12-05T08:00:00+00:00",
                captured="2026-12-06T01:31:25+00:00"),
        _packet("yt-1", "youtube", "2026-12-05T14:00:00+00:00",
                captured="2026-12-06T04:38:24+00:00"),
    ]
    events = detect_spillover(packets, ROSTER)
    assert len(events) == 1
    assert events[0].packet_ids == ["fb-1", "yt-1"]
    assert events[0].first_seen_at == "2026-12-05T08:00:00+00:00"
    assert events[0].last_seen_at == "2026-12-05T14:00:00+00:00"


def test_capture_time_is_fallback_without_published_date():
    # No published date anywhere: capture time stands in, as before.
    packets = [
        _packet("fb-1", "facebook", None, captured="2026-12-05T08:00:00+00:00"),
        _packet("yt-1", "youtube", None, captured="2026-12-05T09:00:00+00:00"),
    ]
    events = detect_spillover(packets, ROSTER)
    assert len(events) == 1
    assert events[0].first_seen_at == "2026-12-05T08:00:00+00:00"


def test_undated_packet_is_excluded_not_guessed():
    # No published date and an unparseable capture time: the packet has
    # no clock at all, so it cannot join a burst (and must not crash).
    bad = _packet("fb-bad", "facebook", None, captured="not-a-date")
    good = [
        _packet("fb-1", "facebook", "2026-12-05T08:00:00+00:00"),
        _packet("yt-1", "youtube", "2026-12-05T09:00:00+00:00"),
    ]
    events = detect_spillover([bad] + good, ROSTER)
    assert len(events) == 1
    assert events[0].packet_ids == ["fb-1", "yt-1"]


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


# --- build_spillover_roster: pipeline roster hygiene ------------------------

def test_build_spillover_roster_keeps_phrases_drops_junk():
    from s05_spillover.spillover import build_spillover_roster

    nodes = [
        {"node_id": "n1", "canonical_name": "Creator Alpha"},
        {"node_id": "n2", "canonical_name": "Rajab Butt"},
        {"node_id": "n3", "canonical_name": "The Current"},
        {"node_id": "n4", "canonical_name": "AI"},
        {"node_id": "n5", "canonical_name": "YouTube"},
        {"node_id": "n6", "canonical_name": "It"},
        {"node_id": "n7", "canonical_name": "@No"},
        {"node_id": "n8", "canonical_name": "Hate"},
        {"node_id": "n9", "canonical_name": "Dawn"},
        {"node_id": "n10", "canonical_name": "@PUBG"},
        {"node_id": "n11", "canonical_name": "Wife"},
        {"node_id": "n12", "canonical_name": "Creator Alpha"},
        {"node_id": "n13", "canonical_name": ""},
        {"node_id": "n14"},
    ]
    roster = build_spillover_roster(nodes)
    # Multi-word phrases survive (even outlet names — see docstring).
    assert roster == ["Creator Alpha", "Rajab Butt", "The Current"]
    # Single tokens never survive: substring matching would let them
    # hide inside unrelated words ("It" inside "with", "AI" inside
    # "said") and fuse unrelated packets into fake events.
    for junk in ("AI", "YouTube", "It", "@No", "Hate", "Dawn", "@PUBG",
                 "Wife"):
        assert junk not in roster


def test_build_spillover_roster_empty_snapshot_is_empty():
    from s05_spillover.spillover import build_spillover_roster

    assert build_spillover_roster([]) == []
    assert build_spillover_roster(None) == []
