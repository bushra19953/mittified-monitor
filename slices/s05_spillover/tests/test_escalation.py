"""Tests for task 47 — FIR / court / police escalation triggers."""

from s05_spillover.tests.helpers import ROSTER, load_packets
from s05_spillover.escalation import check_escalation, classify_trigger


def test_classify_trigger_prefers_metric_then_markers():
    news = load_packets("news_packets.json")
    assert classify_trigger(news[0]) == "fir"     # metrics notice_kind
    assert classify_trigger(news[1]) == "court"   # metrics notice_kind
    assert classify_trigger(news[2]) == "news"    # plain TV debate
    assert classify_trigger(news[3]) == "news"    # weather, no markers


def test_classify_trigger_rejects_non_news_packets():
    feed = load_packets("feed_packets.json")
    assert classify_trigger(feed[0]) is None  # an X post is not a trigger


def test_fir_escalates_story_to_high_stakes():
    news = load_packets("news_packets.json")
    alert = check_escalation(ROSTER, news, "2026-12-05T08:00:00+00:00")
    assert alert is not None
    assert alert.trigger_kind == "fir"
    assert alert.level == "high_stakes"
    assert alert.trigger_url == "https://news.example.com/pk/story-1"
    assert set(alert.entities) == set(ROSTER)
    assert "high stakes" in alert.reason


def test_court_alone_is_escalated_not_high_stakes():
    news = [p for p in load_packets("news_packets.json") if p.packet_id == "pkt-news-002"]
    alert = check_escalation(ROSTER, news, "2026-12-05T08:00:00+00:00")
    assert alert is not None
    assert alert.trigger_kind == "court"
    assert alert.level == "escalated"


def test_no_match_means_no_alert():
    news = load_packets("news_packets.json")
    assert check_escalation(["Nobody Here"], news, "2026-12-05T08:00:00+00:00") is None


def test_trigger_outside_window_is_ignored():
    news = load_packets("news_packets.json")
    assert check_escalation(
        ROSTER, news, "2026-12-01T08:00:00+00:00", window_hours=72.0
    ) is None  # 4 days before the FIR packet
