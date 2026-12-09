"""YouTube community-post collector tests.

Fixture data only — no network, no real handles (fake channel ids
``UCfakeChan0001`` / ``UCfakeChan0002``, fake post ids
``UgkxFakePost0001`` …), no real post text. The page fetcher is a
fake: it answers from canned HTML shaped like a real YouTube
community page (``var ytInitialData`` with
``backstagePostThreadRenderer`` entries, real field names).
"""

import configparser
import json
import os

import pytest

from sweep import SweepRunner
from youtube_community import (
    DEFAULT_MAX_POSTS_PER_CHANNEL,
    YoutubeCommunityAdapter,
    channels_from_config,
    extract_posts,
    parse_relative_time,
    post_to_packet,
)

NOW = "2026-12-09T06:00:00+00:00"

CHAN_A = "UCfakeChan0001"
CHAN_B = "UCfakeChan0002"
POST_1 = "UgkxFakePost0001"
POST_2 = "UgkxFakePost0002"
POST_3 = "UgkxFakePost0003"


def _post_renderer(post_id, text, published, author,
                   attachment=None):
    renderer = {
        "postId": post_id,
        "authorText": {"runs": [{"text": author}]},
        "contentText": {"runs": [{"text": text}]},
        "publishedTimeText": {"runs": [{"text": published}]},
    }
    if attachment:
        renderer["backstageAttachment"] = attachment
    return {"post": {"backstagePostRenderer": renderer}}


def _community_html(posts):
    """Canned community page: real nesting, fake content."""
    data = {"contents": [{"itemSectionRenderer": {"contents": [
        {"backstagePostThreadRenderer": p} for p in posts]}}]}
    return ("<html><head></head><body><script>"
            f"var ytInitialData = {json.dumps(data)};</script>"
            "</body></html>")


def _make_fetcher(pages, calls=None):
    """Fake fetcher: channel id (from the URL) -> canned HTML.

    ``pages`` maps channel id to HTML (or an Exception to raise).
    """

    def fetch(url):
        if calls is not None:
            calls.append(url)
        for channel_id, page in pages.items():
            if channel_id in url:
                if isinstance(page, Exception):
                    raise page
                return page
        raise RuntimeError(f"unexpected community URL in test: {url}")

    return fetch


def _ctx(now=NOW, config=None):
    class Ctx:
        pass

    ctx = Ctx()
    ctx.now = now
    ctx.data_dir = ""
    ctx.config = config
    return ctx


# --- extract_posts ---------------------------------------------------------

def test_extract_posts_parses_real_shape():
    html = _community_html([
        _post_renderer(POST_1, "Fake community post one", "6 hours ago",
                       "Fake Creator One"),
        _post_renderer(POST_2, "https://youtu.be/FakeVideo01", "2 days ago",
                       "Fake Creator One",
                       attachment={"videoRenderer": {"videoId": "FakeVideo01"}}),
        _post_renderer(POST_3, "", "1 week ago", "Fake Creator One",
                       attachment={"backstageImageRenderer": {}}),
    ])
    posts = extract_posts(html)
    assert len(posts) == 3
    assert posts[0]["post_id"] == POST_1
    assert posts[0]["text"] == "Fake community post one"
    assert posts[0]["published_relative"] == "6 hours ago"
    assert posts[0]["author"] == "Fake Creator One"
    assert posts[0]["attachment"] == ""
    assert posts[1]["attachment"] == "video"
    assert posts[2]["text"] == ""  # image-only, no caption
    assert posts[2]["attachment"] == "image"


def test_extract_posts_raises_on_consent_page():
    with pytest.raises(RuntimeError, match="consent interstitial"):
        extract_posts("<html><head><title>Before you continue to YouTube"
                      "</title></head><body></body></html>")


def test_extract_posts_ignores_wall_words_in_page_js():
    """Regression (2026-12-09): a real community page carries the
    words "consent", "captcha" and "challenge" as ordinary JS — a
    substring scan fails every real channel. Only the consent
    interstitial title counts as a wall."""
    html = _community_html([
        _post_renderer(POST_1, "Fake community post one", "6 hours ago",
                       "Fake Creator One")])
    html = html.replace(
        "</body>",
        "<script>var x = 'consent captcha challenge';</script></body>")
    posts = extract_posts(html)
    assert len(posts) == 1
    assert posts[0]["post_id"] == POST_1


def test_extract_posts_raises_without_initial_data():
    with pytest.raises(RuntimeError, match="no ytInitialData"):
        extract_posts("<html><body><p>hello</p></body></html>")


def test_extract_posts_raises_on_bad_json():
    with pytest.raises(RuntimeError, match="not valid JSON"):
        extract_posts("<script>var ytInitialData = {oops};</script>")


# --- relative time ----------------------------------------------------------

def test_parse_relative_time_units():
    assert parse_relative_time("just now", now=None) is not None
    base = parse_relative_time("6 hours ago",
                               now=None)  # smoke: parses, returns a time
    assert base is not None
    from datetime import datetime, timezone
    now = datetime(2026, 12, 9, 6, 0, 0, tzinfo=timezone.utc)
    assert parse_relative_time(
        "6 hours ago", now=now).isoformat() == "2026-12-09T00:00:00+00:00"
    assert parse_relative_time(
        "10 days ago", now=now).isoformat() == "2026-11-29T06:00:00+00:00"
    assert parse_relative_time(
        "2 months ago", now=now).isoformat() == "2026-10-10T06:00:00+00:00"
    assert parse_relative_time(
        "3 years ago (edited)", now=now).isoformat() == \
        "2023-12-10T06:00:00+00:00"
    assert parse_relative_time("45 minutes ago", now=now).isoformat() == \
        "2026-12-09T05:15:00+00:00"
    assert parse_relative_time("sometime", now=now) is None
    assert parse_relative_time("", now=now) is None


# --- post_to_packet ---------------------------------------------------------

def test_post_to_packet_kind_post_real_fields():
    post = {"post_id": POST_1, "text": "Fake community post one",
            "published_relative": "6 hours ago",
            "author": "Fake Creator One", "attachment": ""}
    packet = post_to_packet(post, channel_id=CHAN_A, now=NOW)
    assert packet is not None
    assert packet.kind == "post"  # never a clip: /post/ stays a post
    assert packet.platform == "youtube"
    assert packet.source_url == f"https://www.youtube.com/post/{POST_1}"
    assert packet.packet_id == f"youtube-community-{POST_1}"
    assert packet.creator_handle == "Fake Creator One"
    assert packet.text == "Fake community post one"
    assert packet.captured_at == NOW
    # Approximate by construction: relative text only, flagged as such.
    assert packet.metrics["published"] == "2026-12-09T00:00:00+00:00"
    assert packet.metrics["published_approximate"] is True
    assert packet.metrics["published_relative"] == "6 hours ago"
    assert packet.metrics["channel_id"] == CHAN_A
    assert packet.metrics["post_id"] == POST_1


def test_post_to_packet_unparseable_time_keeps_raw_text():
    post = {"post_id": POST_1, "text": "Fake post",
            "published_relative": "sometime",
            "author": "Fake Creator One", "attachment": ""}
    packet = post_to_packet(post, channel_id=CHAN_A, now=NOW)
    assert packet is not None
    assert packet.metrics["published"] == "sometime"
    assert packet.metrics["published_parse_failed"] is True
    assert "published_approximate" not in packet.metrics


def test_post_to_packet_skips_empty_text_and_missing_id():
    assert post_to_packet(
        {"post_id": POST_1, "text": "", "published_relative": "1 day ago",
         "author": "Fake Creator One", "attachment": "image"},
        channel_id=CHAN_A, now=NOW) is None
    assert post_to_packet(
        {"post_id": "", "text": "Fake post",
         "published_relative": "1 day ago",
         "author": "Fake Creator One", "attachment": ""},
        channel_id=CHAN_A, now=NOW) is None


def test_post_to_packet_author_falls_back_to_channel_id():
    packet = post_to_packet(
        {"post_id": POST_1, "text": "Fake post",
         "published_relative": "1 day ago", "author": "",
         "attachment": ""},
        channel_id=CHAN_A, now=NOW)
    assert packet.creator_handle == CHAN_A


# --- channels_from_config ---------------------------------------------------

def test_channels_from_config_parses_mirror_urls():
    cfg = configparser.ConfigParser()
    cfg.read_string(
        "[mirrors]\n"
        "youtube = https://www.youtube.com/feeds/videos.xml"
        f"?channel_id={CHAN_A}, "
        "https://www.youtube.com/feeds/videos.xml"
        f"?channel_id={CHAN_B}, "
        "https://www.youtube.com/feeds/videos.xml"
        f"?channel_id={CHAN_A}\n")
    assert channels_from_config(cfg) == [CHAN_A, CHAN_B]  # deduped, order


def test_channels_from_config_missing_section_is_empty():
    assert channels_from_config(configparser.ConfigParser()) == []
    assert channels_from_config(None) == []


# --- adapter poll -----------------------------------------------------------

def test_poll_returns_posts_capped_per_channel():
    posts = [_post_renderer(f"UgkxFakePost{i:04d}", f"Fake post {i}",
                            "1 day ago", "Fake Creator One")
             for i in range(7)]
    adapter = YoutubeCommunityAdapter(
        [CHAN_A, CHAN_B], max_posts_per_channel=3,
        fetcher=_make_fetcher({CHAN_A: _community_html(posts),
                               CHAN_B: _community_html([])}),
        sleep=lambda s: None, min_interval_s=0)
    packets = adapter.poll(ctx=_ctx())
    assert len(packets) == 3  # capped at 3 per channel, not 7
    assert all(p.kind == "post" for p in packets)
    assert adapter.channels_ok == 1
    assert adapter.channels_empty == 1
    assert adapter.channels_failed == 0


def test_poll_skips_failed_channel_keeps_others():
    adapter = YoutubeCommunityAdapter(
        [CHAN_A, CHAN_B],
        fetcher=_make_fetcher({
            CHAN_A: RuntimeError("boom"),
            CHAN_B: _community_html([
                _post_renderer(POST_1, "Fake post", "1 day ago",
                               "Fake Creator One")])}),
        sleep=lambda s: None, min_interval_s=0)
    packets = adapter.poll(ctx=_ctx())
    assert len(packets) == 1
    assert packets[0].packet_id == f"youtube-community-{POST_1}"
    assert adapter.channels_failed == 1
    assert adapter.channels_ok == 1


def test_poll_raises_when_all_channels_fail():
    adapter = YoutubeCommunityAdapter(
        [CHAN_A, CHAN_B],
        fetcher=_make_fetcher({CHAN_A: RuntimeError("boom"),
                               CHAN_B: RuntimeError("boom")}),
        sleep=lambda s: None, min_interval_s=0)
    with pytest.raises(RuntimeError, match="every channel failed"):
        adapter.poll(ctx=_ctx())


def test_poll_empty_channel_counts_not_error():
    adapter = YoutubeCommunityAdapter(
        [CHAN_A],
        fetcher=_make_fetcher({CHAN_A: _community_html([])}),
        sleep=lambda s: None, min_interval_s=0)
    assert adapter.poll(ctx=_ctx()) == []
    assert adapter.channels_empty == 1
    assert adapter.channels_failed == 0


def test_poll_reads_channel_ids_from_config_when_none_given():
    cfg = configparser.ConfigParser()
    cfg.read_string(
        "[mirrors]\n"
        "youtube = https://www.youtube.com/feeds/videos.xml"
        f"?channel_id={CHAN_A}\n")
    calls = []
    adapter = YoutubeCommunityAdapter(
        fetcher=_make_fetcher({CHAN_A: _community_html([
            _post_renderer(POST_1, "Fake post", "1 day ago",
                           "Fake Creator One")])}, calls),
        sleep=lambda s: None, min_interval_s=0)
    packets = adapter.poll(ctx=_ctx(config=cfg))
    assert len(packets) == 1
    assert CHAN_A in calls[0]


def test_defaults_cover_five_posts_per_channel():
    assert DEFAULT_MAX_POSTS_PER_CHANNEL == 5


# --- runner integration -----------------------------------------------------

def _read_jsonl(base, name):
    path = os.path.join(base, f"{name}.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_runner_stores_community_packets_and_dedupes(tmp_path):
    adapter = YoutubeCommunityAdapter(
        [CHAN_A],
        fetcher=_make_fetcher({CHAN_A: _community_html([
            _post_renderer(POST_1, "Fake community post one",
                           "6 hours ago", "Fake Creator One"),
            _post_renderer(POST_2, "Fake community post two",
                           "2 days ago", "Fake Creator One")])}),
        sleep=lambda s: None, min_interval_s=0)
    report = SweepRunner(base=str(tmp_path)).run([adapter], now=NOW)
    assert report.total_packets == 2
    assert report.failed_surfaces == []
    assert report.blocked == 0  # attribution gate accepts post packets
    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 2
    assert {p["platform"] for p in stored} == {"youtube"}
    assert {p["kind"] for p in stored} == {"post"}
    assert all(p["source_url"].startswith("https://www.youtube.com/post/")
               for p in stored)
    assert all(p["creator_handle"] and p["captured_at"] for p in stored)
    assert all(p["metrics"].get("published_approximate") is True
               for p in stored)
    # Repeat pass dedupes on packet_id (task 18).
    report2 = SweepRunner(base=str(tmp_path)).run([adapter], now=NOW)
    assert report2.total_packets == 0
    assert report2.duplicates == 2
