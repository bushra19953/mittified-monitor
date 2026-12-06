"""Tests for the NEWS surface wiring (tasks 42/47) — news_feeds.py.

All fixtures are local bytes / fictional creators. No network calls.
The live verification (HTTP 200 + real items, 2026-12-06) is recorded
in news_feeds.py itself (VERIFIED_FEEDS / DROPPED_FEEDS docstrings);
these tests prove the wiring that consumes those verified URLs: the
registry shape, the Google News <source>-as-handle parse the
attribution gate depends on, the shared per-host pacing across the
five news.google.com feeds, and the task-42/47 pairing + escalation
glue over swept packets.
"""

from pathlib import Path

import pytest
from s02_sweep import rss as rss_module
from s02_sweep.rss import RssAdapter

from mittified_monitor.core.models import AssetPacket
from s05_spillover.escalation import classify_trigger
from s05_spillover.news_feeds import (
    ALTERNATE_GENERAL_FEEDS,
    DROPPED_FEEDS,
    VERIFIED_FEEDS,
    config_lines,
    desks_for_feeds,
    news_adapters,
    pair_swept_news,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NOW = "2026-12-06T06:00:00+00:00"
ROSTER = ["Creator Alpha", "Rival Gamma"]


def _fixture_bytes() -> bytes:
    return (FIXTURES / "google_news_sample.xml").read_bytes()


def _creator_packet(text: str) -> AssetPacket:
    return AssetPacket(
        packet_id="yt-0000000001",
        source_url="https://www.youtube.com/watch?v=fixture1",
        captured_at=NOW,
        creator_handle="creator_alpha",
        platform="youtube",
        kind="post",
        text=text,
    )


# --- Registry: verified feeds -------------------------------------------------


def test_verified_feeds_are_six_https_urls_unique():
    urls = [f.url for f in VERIFIED_FEEDS]
    assert len(VERIFIED_FEEDS) == 6
    assert len(set(urls)) == 6
    assert all(u.startswith("https://") for u in urls)
    assert len({f.feed_id for f in VERIFIED_FEEDS}) == 6


def test_verified_feeds_cover_pk_and_in_news_desks():
    desks = desks_for_feeds()
    assert {d.region for d in desks} >= {"pk", "in"}
    assert {d.kind for d in desks} == {"news"}
    assert {d.desk_id for d in desks} == {"gnews_pk", "gnews_in", "dawn_home"}


def test_five_google_news_search_feeds_share_one_host_one_desk():
    gnews = [f for f in VERIFIED_FEEDS if "news.google.com" in f.url]
    assert len(gnews) == 5
    assert {f.desk_id for f in gnews} == {"gnews_pk", "gnews_in"}
    assert all("rss/search?q=" in f.url for f in gnews)


def test_verified_feed_urls_have_no_percent_sign():
    """configparser raises InterpolationSyntaxError on ANY '%' in a
    value, so a %-encoded query URL in config.ini would crash --sweep
    before any feed runs. Verified URLs must stay %-free (the unquoted
    queries return the same items live)."""
    import configparser

    assert all("%" not in f.url for f in VERIFIED_FEEDS)
    cfg = configparser.ConfigParser()
    cfg.read_string("[mirrors]\n" + config_lines())
    assert cfg.items("mirrors")[0][1].count("news.google.com") == 5


def test_dropped_feeds_are_not_in_verified_list():
    dropped_urls = {d.url for d in DROPPED_FEEDS}
    assert not (dropped_urls & {f.url for f in VERIFIED_FEEDS})
    assert len(DROPPED_FEEDS) == 4
    assert all(d.evidence for d in DROPPED_FEEDS)


def test_alternate_general_feeds_are_not_wired_by_default():
    alt_urls = {a.url for a in ALTERNATE_GENERAL_FEEDS}
    assert not (alt_urls & {f.url for f in VERIFIED_FEEDS})


def test_config_lines_lists_every_verified_url_once():
    lines = config_lines()
    assert lines.startswith("# NEWS feeds")
    assert lines.strip().splitlines()[-1].startswith("news = ")
    for feed in VERIFIED_FEEDS:
        assert lines.count(feed.url) == 1


def test_news_adapters_use_news_surface_in_registry_order():
    adapters = news_adapters()
    assert len(adapters) == len(VERIFIED_FEEDS)
    assert [a.surface for a in adapters] == ["news"] * len(VERIFIED_FEEDS)
    assert [a.feed_url for a in adapters] == [f.url for f in VERIFIED_FEEDS]


# --- Adapter parse: Google News RSS shape ------------------------------------


def test_google_news_fixture_parses_source_as_handle():
    raw = _fixture_bytes()
    adapter = RssAdapter(
        "https://news.google.com/rss/search?q=Creator+Alpha",
        surface="news",
        opener=lambda url: raw,
        sleep=lambda s: None,
    )
    packets = adapter.fetch(now=NOW)
    # 2 usable items; the title-less and link-less items are skipped.
    assert len(packets) == 2
    assert [p.creator_handle for p in packets] == ["Dawn", "The Express Tribune"]
    assert all(p.platform == "news" for p in packets)
    assert packets[0].text.startswith("Creator Alpha indicted")
    assert packets[0].source_url.startswith("https://news.google.com/rss/articles/")
    assert packets[0].metrics["published"] == "2026-12-05T08:00:00+00:00"  # FIX 5: ISO-8601 normalized at ingest
    assert packets[0].metrics["feed_url"].startswith("https://news.google.com/rss/")
    # Attribution gate (task 17) passes: handle + https URL + timestamp.
    assert all(p.creator_handle.strip() and p.source_url and p.captured_at
               for p in packets)


def test_google_news_packet_ids_stable_across_parses():
    raw = _fixture_bytes()
    opener = lambda url: raw  # noqa: E731
    first = RssAdapter("https://news.google.com/rss/search?q=x", surface="news",
                       opener=opener, sleep=lambda s: None).fetch(now=NOW)
    second = RssAdapter("https://news.google.com/rss/search?q=x", surface="news",
                        opener=opener, sleep=lambda s: None).fetch(now=NOW)
    assert [p.packet_id for p in first] == [p.packet_id for p in second]


def test_dawn_style_author_item_prefers_author_over_source():
    raw = b"""<?xml version="1.0"?><rss version="2.0"><channel>
      <title>Dawn</title>
      <item><title>Creator Alpha story</title>
      <link>https://www.dawn.com/news/1</link>
      <guid>https://www.dawn.com/news/1</guid>
      <pubDate>Sat, 05 Dec 2026 08:00:00 +0500</pubDate>
      <author>none@none.com (Reuters)</author>
      <source url="https://www.dawn.com">Dawn</source></item>
    </channel></rss>"""
    adapter = RssAdapter("https://www.dawn.com/feeds/home", surface="news",
                         opener=lambda url: raw, sleep=lambda s: None)
    packets = adapter.fetch(now=NOW)
    assert len(packets) == 1
    assert packets[0].creator_handle == "none@none.com (Reuters)"


def test_unparseable_feed_returns_no_packets():
    adapter = RssAdapter("https://example.invalid/rss", surface="news",
                         opener=lambda url: b"<html>not rss",
                         sleep=lambda s: None)
    assert adapter.fetch(now=NOW) == []


# --- Shared per-host pacing (rss.py) ------------------------------------------


@pytest.fixture(autouse=True)
def _reset_host_clock():
    rss_module._HOST_LAST_FETCH.clear()
    yield
    rss_module._HOST_LAST_FETCH.clear()


def test_second_adapter_same_host_waits_full_interval():
    raw = _fixture_bytes()
    slept: list[float] = []
    opener = lambda url: raw  # noqa: E731
    first = RssAdapter("https://news.google.com/rss/search?q=a", surface="news",
                       opener=opener, sleep=slept.append)
    second = RssAdapter("https://news.google.com/rss/search?q=b", surface="news",
                        opener=opener, sleep=slept.append)
    first.fetch(now=NOW)
    assert slept == []  # fresh host: no wait
    second.fetch(now=NOW)
    assert len(slept) == 1
    # Full interval is 2.0 minus the sub-second real time between the
    # two fetches; 1.0 tolerates scheduling delay on a loaded box
    # (parallel agents) while still proving a real ~2s host wait.
    assert slept[0] >= 1.0


def test_adapters_on_different_hosts_do_not_wait_for_each_other():
    raw = _fixture_bytes()
    slept: list[float] = []
    opener = lambda url: raw  # noqa: E731
    RssAdapter("https://news.google.com/rss/search?q=a", surface="news",
               opener=opener, sleep=slept.append).fetch(now=NOW)
    RssAdapter("https://www.dawn.com/feeds/home", surface="news",
               opener=opener, sleep=slept.append).fetch(now=NOW)
    assert slept == []


# --- Pairing + escalation glue (tasks 42/47) ---------------------------------


def test_pair_swept_news_pairs_creator_with_matching_news():
    raw = _fixture_bytes()
    news = RssAdapter("https://news.google.com/rss/search?q=x", surface="news",
                      opener=lambda url: raw, sleep=lambda s: None).fetch(now=NOW)
    creator = _creator_packet("Creator Alpha responds to the FIR claims")
    pairs, alerts = pair_swept_news([creator], news, entity_roster=ROSTER)
    assert pairs, "roster entity Creator Alpha is in both texts"
    assert all(p.creator_packet_id == creator.packet_id for p in pairs)
    assert {p.pair_kind for p in pairs} == {"news"}
    assert all(p.shared_entities == ["Creator Alpha"] for p in pairs)
    # The FIR item escalates the story to high_stakes (task 47).
    assert alerts and alerts[0].level == "high_stakes"
    assert alerts[0].trigger_kind == "fir"
    assert "Creator Alpha" in alerts[0].entities


def test_pair_swept_news_no_roster_overlap_no_pair_no_alert():
    raw = _fixture_bytes()
    news = RssAdapter("https://news.google.com/rss/search?q=x", surface="news",
                      opener=lambda url: raw, sleep=lambda s: None).fetch(now=NOW)
    creator = _creator_packet("Unrelated creator talks about cooking")
    pairs, alerts = pair_swept_news([creator], news, entity_roster=ROSTER)
    assert pairs == []
    assert alerts == []


def test_pair_swept_news_without_roster_raises_no_alert():
    raw = _fixture_bytes()
    news = RssAdapter("https://news.google.com/rss/search?q=x", surface="news",
                      opener=lambda url: raw, sleep=lambda s: None).fetch(now=NOW)
    creator = _creator_packet("Creator Alpha responds to the FIR claims")
    _, alerts = pair_swept_news([creator], news, entity_roster=None)
    assert alerts == []  # alerts need named entities, never a keyword guess


def test_fir_news_packet_classifies_as_trigger():
    raw = _fixture_bytes()
    news = RssAdapter("https://news.google.com/rss/search?q=x", surface="news",
                      opener=lambda url: raw, sleep=lambda s: None).fetch(now=NOW)
    fir = next(p for p in news if "FIR lodged" in p.text)
    assert classify_trigger(fir) == "fir"
