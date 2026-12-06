"""Tests for task 41 — unified feed."""

from s05_spillover.tests.helpers import load_packets
from s05_spillover.unified_feed import SurfaceError, feed_coverage, merge_feed


def _by_platform(packets):
    out = {}
    for p in packets:
        out.setdefault(p.platform, []).append(p)
    return out


def test_merge_orders_newest_first_and_counts_surfaces():
    sources = _by_platform(load_packets("feed_packets.json"))
    result = merge_feed(sources)
    assert len(result.items) == 9
    assert result.items[0].packet_id == "pkt-yt-002"  # 11:00, newest
    assert result.items[-1].packet_id == "pkt-fb-001"  # 07:30, oldest
    assert result.per_surface_counts["youtube"] == 3
    assert result.per_surface_counts["instagram"] == 2
    assert result.per_surface_counts["x"] == 2
    assert result.per_surface_counts["facebook"] == 1
    assert result.per_surface_counts["tiktok"] == 1
    assert result.per_surface_counts["news"] == 0


def test_merge_dedups_by_source_url():
    packets = load_packets("feed_packets.json")
    sources = _by_platform(packets)
    sources["youtube"] = sources["youtube"] + [packets[2]]  # pkt-yt-001 twice
    result = merge_feed(sources)
    assert result.duplicates_dropped == 1
    assert len(result.items) == 9
    assert len({p.source_url for p in result.items}) == 9


def test_surface_error_never_stalls_other_surfaces():
    sources = _by_platform(load_packets("feed_packets.json"))
    sources["tiktok"] = SurfaceError("tiktok", "rate_limit")
    result = merge_feed(sources)
    assert len(result.items) == 8  # everything except the TikTok packet
    assert result.per_surface_counts["tiktok"] == 0
    assert len(result.failed_surfaces) == 1
    assert result.failed_surfaces[0].platform == "tiktok"
    assert result.failed_surfaces[0].reason == "rate_limit"
    # YouTube / Instagram / X still merged.
    assert result.per_surface_counts["youtube"] == 3


def test_empty_sources_yield_empty_feed():
    result = merge_feed({})
    assert result.items == []
    assert result.duplicates_dropped == 0
    assert feed_coverage(result)["total_items"] == 0


def test_coverage_summary_names_live_and_failed():
    sources = _by_platform(load_packets("feed_packets.json"))
    sources["news"] = SurfaceError("news", "blank_response")
    result = merge_feed(sources)
    summary = feed_coverage(result)
    assert summary["total_items"] == 9
    assert "youtube" in summary["live_surfaces"]
    assert summary["failed_surfaces"] == ["news"]
    assert "news" in summary["empty_surfaces"]
