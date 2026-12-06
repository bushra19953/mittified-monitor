"""Tests for task 43 — TikTok blind-spot triangulation."""

import pytest

from mittified_monitor.core.models import AssetPacket
from s05_spillover.tests.helpers import ROSTER, load_packets
from s05_spillover.tiktok_triangulation import (
    detect_tiktok_origin,
    enqueue_tiktok_urls,
    find_tiktok_spillover,
    find_tiktok_urls,
    scan_packets_for_tiktok_origin,
    tiktok_coverage,
    triangulate,
)


class FakeQueue:
    """BookmarkQueue stand-in: records enqueues, honours open_items."""

    def __init__(self, already_open=()):
        self._open = [{"url": u} for u in already_open]
        self.enqueued = []

    def open_items(self):
        return list(self._open) + [
            {"url": item["url"]} for item in self.enqueued
        ]

    def enqueue(self, url, handle, surface, reason, now=None):
        item = {"url": url, "handle": handle, "surface": surface,
                "reason": reason}
        self.enqueued.append(item)
        return item


def _by_id(packets):
    return {p.packet_id: p for p in packets}


def test_triangulation_corroroborated_on_all_three_surfaces():
    packets = load_packets("feed_packets.json")
    result = triangulate(
        event_id="evt-alpha-gamma",
        event_text="Creator Alpha vs Rival Gamma",
        event_entities=ROSTER,
        event_at="2026-12-05T08:00:00+00:00",
        packets=packets,
    )
    assert result.verdict == "corroborated"
    assert result.coverage == 1.0
    assert {c["platform"] for c in result.corroborations} == {
        "youtube_shorts", "instagram_reels", "x_clips",
    }
    assert result.tiktok_direct is True  # pkt-tt-001 is direct TikTok evidence


def test_triangulation_weak_with_one_surface():
    packets = [p for p in load_packets("feed_packets.json")
               if p.packet_id == "pkt-yt-short-001"]
    result = triangulate(
        event_id="evt-short-only",
        event_text="Creator Alpha vs Rival Gamma",
        event_entities=ROSTER,
        event_at="2026-12-05T08:00:00+00:00",
        packets=packets,
    )
    assert result.verdict == "weak"
    assert result.coverage == pytest.approx(1 / 3, abs=0.001)
    assert result.tiktok_direct is False


def test_triangulation_unconfirmed_with_no_reposts():
    packets = [p for p in load_packets("feed_packets.json")
               if p.packet_id == "pkt-yt-002"]
    result = triangulate(
        event_id="evt-cooking",
        event_text="Creator Beta cooking show",
        event_entities=["Creator Beta"],
        event_at="2026-12-05T08:00:00+00:00",
        packets=packets,
    )
    assert result.verdict == "unconfirmed"
    assert result.coverage == 0.0
    assert result.corroborations == []


def test_triangulation_respects_time_window():
    packets = load_packets("feed_packets.json")
    result = triangulate(
        event_id="evt-stale",
        event_text="Creator Alpha vs Rival Gamma",
        event_entities=ROSTER,
        event_at="2026-12-01T08:00:00+00:00",  # 4 days before the reposts
        packets=packets,
        window_hours=48.0,
    )
    assert result.verdict == "unconfirmed"


def test_tiktok_coverage_gauge():
    packets = load_packets("feed_packets.json")
    gauge = tiktok_coverage(packets)
    assert gauge["total_packets"] == 9
    assert gauge["tiktok_direct"] == 1
    assert gauge["tiktok_direct_share"] == pytest.approx(1 / 9, abs=0.001)
    assert tiktok_coverage([]) == {
        "total_packets": 0, "tiktok_direct": 0, "tiktok_direct_share": 0.0,
    }


# --- Per-packet TikTok-origin detector (new in this task) ---

def test_origin_marker_roman_urdu_tiktok_pe_on_short():
    packets = _by_id(load_packets("tiktok_origin_packets.json"))
    signal = detect_tiktok_origin(packets["pkt-tt-short-001"])
    assert signal is not None
    assert signal.kind == "origin_marker"
    assert signal.evidence == "tiktok pe"
    assert signal.confidence == 0.9  # phrase + repost surface
    assert signal.platform == "youtube"


def test_bare_tiktok_token_flags_only_on_repost_surface():
    packets = _by_id(load_packets("tiktok_origin_packets.json"))
    # Short with only a #tiktok hashtag: /shorts/ URL surface, no metrics tag.
    signal = detect_tiktok_origin(packets["pkt-tt-short-002"])
    assert signal is not None
    assert signal.kind == "origin_marker"
    assert signal.evidence == "tiktok"
    assert signal.confidence == 0.75


def test_bare_tiktok_topic_in_long_form_does_not_flag():
    packets = _by_id(load_packets("tiktok_origin_packets.json"))
    # "TikTok ban explained" is ABOUT TikTok, not FROM TikTok.
    assert detect_tiktok_origin(packets["pkt-tt-long-001"]) is None


def test_origin_phrase_flags_even_off_surface():
    packets = _by_id(load_packets("tiktok_origin_packets.json"))
    signal = detect_tiktok_origin(packets["pkt-tt-long-002"])
    assert signal is not None
    assert signal.evidence == "from tiktok"
    assert signal.confidence == 0.8  # phrase, but not a repost surface


def test_tiktok_url_in_x_clip_post_beats_marker():
    packets = _by_id(load_packets("tiktok_origin_packets.json"))
    signal = detect_tiktok_origin(packets["pkt-tt-xclip-001"])
    assert signal is not None
    assert signal.kind == "tiktok_url"
    assert signal.evidence == "https://vm.tiktok.com/ZMabc123/"
    assert signal.confidence == 0.95


def test_reposted_from_tiktok_reel():
    packets = _by_id(load_packets("tiktok_origin_packets.json"))
    signal = detect_tiktok_origin(packets["pkt-tt-reel-001"])
    assert signal is not None
    assert signal.evidence == "reposted from tiktok"
    assert signal.confidence == 0.9


def test_direct_tiktok_packet_is_not_a_triangulation_signal():
    packets = _by_id(load_packets("tiktok_origin_packets.json"))
    assert detect_tiktok_origin(packets["pkt-tt-direct-001"]) is None


def test_plain_short_with_no_markers_does_not_flag():
    packets = _by_id(load_packets("tiktok_origin_packets.json"))
    assert detect_tiktok_origin(packets["pkt-tt-cook-001"]) is None


def test_find_tiktok_urls_extracts_both_short_link_hosts():
    packets = _by_id(load_packets("tiktok_origin_packets.json"))
    urls = find_tiktok_urls(packets["pkt-tt-xclip-002"].text)
    assert urls == [
        "https://www.tiktok.com/@rival_gamma/video/999",
        "https://vt.tiktok.com/ZSxyz789/",
    ]
    assert find_tiktok_urls("no links here at all") == []
    assert find_tiktok_urls("") == []


def test_scan_counts_all_origin_signals():
    packets = load_packets("tiktok_origin_packets.json")
    signals = scan_packets_for_tiktok_origin(packets)
    assert {s.packet_id for s in signals} == {
        "pkt-tt-short-001", "pkt-tt-short-002", "pkt-tt-xclip-001",
        "pkt-tt-reel-001", "pkt-tt-long-002", "pkt-tt-xclip-002",
    }
    assert scan_packets_for_tiktok_origin([]) == []


def test_triangulate_picks_up_metrics_less_shorts_url():
    # The live RSS collector never sets metrics.short; the /shorts/ URL
    # alone must still count as a youtube_shorts corroboration.
    packets = [p for p in load_packets("tiktok_origin_packets.json")
               if p.packet_id == "pkt-tt-short-002"]
    result = triangulate(
        event_id="evt-url-short",
        event_text="Rival Gamma dance",
        event_entities=["Rival Gamma"],
        event_at="2026-12-05T09:00:00+00:00",
        packets=packets,
    )
    assert result.verdict == "weak"
    assert result.corroborations[0]["platform"] == "youtube_shorts"


def test_triangulate_picks_up_untagged_instagram_p_post():
    # Task 43 (second-brain decision 2026-12-06): the live IG collector
    # surfaces cross-posts as /p/ feed posts with no repost tag (live
    # case: Ducky "Reverse" https://www.instagram.com/p/DYRQUCdIOG3/).
    # The /p/ URL alone must count as an instagram_reels corroboration.
    packets = [p for p in load_packets("tiktok_origin_packets.json")
               if p.packet_id == "pkt-tt-igpost-001"]
    result = triangulate(
        event_id="evt-url-igpost",
        event_text="Rival Gamma live Q&A",
        event_entities=["Rival Gamma"],
        event_at="2026-12-05T09:00:00+00:00",
        packets=packets,
    )
    assert result.verdict == "weak"
    assert result.coverage == pytest.approx(1 / 3, abs=0.001)
    assert result.corroborations[0]["platform"] == "instagram_reels"
    assert result.corroborations[0]["url"] == "https://instagram.example.com/p/tt1"


def test_triangulate_matches_entity_in_creator_handle_only():
    # Live case shape: an Instagram /p/ post whose caption names nobody
    # ("Reverse") while the entity lives only in the poster's handle.
    # Text-only _matches missed it; the handle path must corroborate.
    # Fictional handle in the existing fixture style ("creator_alpha").
    packet = AssetPacket(
        packet_id="pkt-tt-ighandle-001",
        source_url="https://instagram.example.com/p/handle1",
        captured_at="2026-12-05T09:00:00+00:00",
        creator_handle="@Creator_Alpha",
        platform="instagram",
        kind="post",
        text="Reverse",
    )
    result = triangulate(
        event_id="evt-handle-only",
        event_text="Reverse",
        event_entities=["Creator Alpha"],
        event_at="2026-12-05T09:00:00+00:00",
        packets=[packet],
    )
    assert result.verdict == "weak"
    assert result.coverage == pytest.approx(1 / 3, abs=0.001)
    assert result.corroborations[0]["platform"] == "instagram_reels"
    assert result.corroborations[0]["url"] == \
        "https://instagram.example.com/p/handle1"


def test_triangulate_handle_path_does_not_match_unrelated_entity():
    # Same handle-only post, but the event entity is someone else:
    # the handle must not corroborate it.
    packet = AssetPacket(
        packet_id="pkt-tt-ighandle-001",
        source_url="https://instagram.example.com/p/handle1",
        captured_at="2026-12-05T09:00:00+00:00",
        creator_handle="@Creator_Alpha",
        platform="instagram",
        kind="post",
        text="Reverse",
    )
    result = triangulate(
        event_id="evt-handle-other",
        event_text="Reverse",
        event_entities=["Rival Gamma"],
        event_at="2026-12-05T09:00:00+00:00",
        packets=[packet],
    )
    assert result.verdict == "unconfirmed"
    assert result.coverage == 0.0
    assert result.corroborations == []


def test_tiktok_spillover_short_plus_news():
    packets = load_packets("tiktok_origin_packets.json")
    spill = find_tiktok_spillover(packets)
    by_origin = {s["origin_packet_id"]: s for s in spill}
    # The viral-clip Short spills onto a news desk item (task 44).
    assert "pkt-tt-short-001" in by_origin
    platforms = {h["platform"] for h in by_origin["pkt-tt-short-001"]["spillover"]}
    assert "news" in platforms
    assert "x" in platforms
    # Every spillover hit is on a different platform from its origin.
    for entry in spill:
        origin_platform = _by_id(packets)[entry["origin_packet_id"]].platform
        assert all(h["platform"] != origin_platform
                   for h in entry["spillover"])
    assert find_tiktok_spillover([]) == []


def test_enqueue_tiktok_urls_dedupes_and_skips_open():
    packets = load_packets("tiktok_origin_packets.json")
    queue = FakeQueue(already_open=[
        "https://www.tiktok.com/@rival_gamma/video/999",
    ])
    created = enqueue_tiktok_urls(packets, queue, now="2026-12-06T06:00:00+00:00")
    urls = [item["url"] for item in created]
    # vm link from the X clip post + the direct TikTok packet's own
    # source_url + vt link from the second clip post, in packet order.
    # The www link was already open, so it is skipped, never re-enqueued.
    assert urls == [
        "https://vm.tiktok.com/ZMabc123/",
        "https://www.tiktok.com/@creator_alpha/video/123",
        "https://vt.tiktok.com/ZSxyz789/",
    ]
    assert all(item["surface"] == "tiktok" for item in created)
    assert all("Gemini Web" in item["reason"] for item in created)
    assert all("never fetched" in item["reason"] for item in created)
    # Second pass enqueues nothing: everything is open now.
    assert enqueue_tiktok_urls(packets, queue) == []


def test_enqueue_tiktok_urls_empty_when_no_links():
    packets = [p for p in load_packets("feed_packets.json")]
    assert enqueue_tiktok_urls(packets, FakeQueue()) == []
