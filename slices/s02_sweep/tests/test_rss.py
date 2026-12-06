"""RSS adapter tests — fixture bytes only, no network."""

import os

from rss import RssAdapter

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _fixture_bytes():
    with open(os.path.join(FIXTURES, "sample_rss.xml"), "rb") as f:
        return f.read()


def test_parses_atom_feed_entries():
    adapter = RssAdapter("https://www.example.com/feed/alpha",
                         surface="youtube",
                         opener=lambda url: _fixture_bytes(),
                         sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch(now="2026-12-01T08:00:00+00:00")
    # 3rd entry has an empty title and is skipped.
    assert len(packets) == 2
    assert packets[0].creator_handle == "creator_alpha"
    assert packets[0].source_url == "https://www.example.com/watch?v=alpha100"
    assert packets[0].text == "Creator Alpha tries the new format"
    assert packets[0].platform == "youtube"
    assert packets[0].metrics["published"] == "2026-12-01T07:30:00+00:00"
    assert packets[1].source_url == "https://www.example.com/watch?v=alpha101"


def test_bad_feed_returns_empty():
    adapter = RssAdapter("https://www.example.com/feed/broken",
                         opener=lambda url: b"not xml at all",
                         sleep=lambda s: None, min_interval_s=0)
    assert adapter.fetch() == []


def test_pacing_enforces_min_interval():
    # The shared per-host clock (_HOST_LAST_FETCH, NEWS wiring) persists
    # across adapters in one process: an earlier test on the same host
    # would make this adapter's FIRST fetch sleep too. Reset it so the
    # test measures this adapter's own instance pacing, as intended.
    import rss as _rss

    _rss._HOST_LAST_FETCH.clear()
    sleeps: list[float] = []
    adapter = RssAdapter("https://www.example.com/feed/alpha",
                         opener=lambda url: _fixture_bytes(),
                         sleep=sleeps.append, min_interval_s=2.0)
    adapter.fetch()
    adapter.fetch()  # immediate second fetch must sleep ~2s
    assert len(sleeps) == 1
    assert 1.9 <= sleeps[0] <= 2.0


def test_opener_receives_feed_url():
    seen: list[str] = []

    def opener(url):
        seen.append(url)
        return _fixture_bytes()

    adapter = RssAdapter("https://www.example.com/feed/alpha",
                         opener=opener, sleep=lambda s: None,
                         min_interval_s=0)
    adapter.fetch()
    assert seen == ["https://www.example.com/feed/alpha"]


def test_poll_satisfies_surface_adapter_protocol():
    """Regression: the runner calls adapter.poll(ctx); RssAdapter must have it."""
    from sweep import SweepContext

    adapter = RssAdapter("https://www.example.com/feed/alpha",
                         surface="youtube",
                         opener=lambda url: _fixture_bytes(),
                         sleep=lambda s: None, min_interval_s=0)
    ctx = SweepContext(data_dir="/tmp/mm_test",
                       now="2026-12-01T08:00:00+00:00")
    packets = adapter.poll(ctx)
    assert len(packets) == 2
    assert all(p.platform == "youtube" for p in packets)


def test_news_and_podcast_kinds_unchanged():
    """Complement to test_youtube_video_entries_are_clips_community_stays_post:
    news entries stay kind="post" (a news item merely linking to a YouTube
    video is still a news report, not a clip), podcasts stay "podcast"."""
    feed = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<feed xmlns="http://www.w3.org/2005/Atom">'
        b'<entry><id>tag:example.com,2026:1</id>'
        b'<title>Article one</title>'
        b'<link href="https://www.example.com/article/1"/>'
        b'<author><name>news_desk</name></author>'
        b'<published>2026-12-01T07:30:00+00:00</published></entry>'
        b'<entry><id>tag:example.com,2026:2</id>'
        b'<title>Article linking a video</title>'
        b'<link href="https://www.youtube.com/watch?v=v9"/>'
        b'<author><name>news_desk</name></author>'
        b'<published>2026-12-01T07:31:00+00:00</published></entry>'
        b'</feed>'
    )
    adapter = RssAdapter("https://www.example.com/feed/news",
                         surface="news",
                         opener=lambda url: feed,
                         sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch(now="2026-12-01T08:00:00+00:00")
    assert len(packets) == 2
    assert all(p.kind == "post" for p in packets)
    adapter = RssAdapter("https://www.example.com/feed/pod",
                         surface="podcasts",
                         opener=lambda url: feed,
                         sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch(now="2026-12-01T08:00:00+00:00")
    assert len(packets) == 2
    assert all(p.kind == "podcast" for p in packets)


def _podcast_fixture_bytes():
    with open(os.path.join(FIXTURES, "sample_podcast_rss.xml"), "rb") as f:
        return f.read()


def test_parses_podcast_rss_items():
    """Podcast RSS: dc:creator is the handle, itunes:duration marks length.

    Without the namespaced-author read, every podcast packet carried an
    empty creator_handle and the attribution gate blocked it outright.
    """
    adapter = RssAdapter("https://www.example.com/podcasts/creator-alpha",
                         surface="podcasts",
                         opener=lambda url: _podcast_fixture_bytes(),
                         sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch(now="2026-12-01T08:00:00+00:00")
    # 4th item has an empty title and is skipped; the 5th has no <link>
    # and lands via its <enclosure> URL.
    assert len(packets) == 4
    first, short, fallback, enclosure_item = packets
    assert first.kind == "podcast"
    assert first.platform == "podcasts"
    assert first.creator_handle == "creator_alpha"
    assert first.source_url == \
        "https://www.example.com/podcasts/creator-alpha/ep1"
    assert first.text == \
        "Creator Alpha revealed that Rival Gamma copied his format"
    assert first.metrics["published"] == "2026-12-01T10:00:00+00:00"
    # FIX 5: RFC-2822 <pubDate> is normalized to ISO-8601 UTC at ingest,
    # with published_iso as the canonical key.
    assert first.metrics["published_iso"] == "2026-12-01T10:00:00+00:00"
    assert first.metrics["podcast"] is True
    assert first.metrics["duration_seconds"] == 3900  # 01:05:00
    assert first.metrics["long_form"] is True
    assert short.metrics["duration_seconds"] == 510  # 00:08:30
    assert short.metrics["long_form"] is False
    # No author anywhere on the item: channel author is the fallback.
    assert fallback.creator_handle == "Creator Alpha Podcast"
    assert fallback.metrics["duration_seconds"] == 2700  # 45:00
    assert fallback.metrics["long_form"] is True
    # No <link>: the <enclosure> audio URL is the packet's source URL,
    # and a bare-seconds <itunes:duration> still parses.
    assert enclosure_item.source_url == "https://www.example.com/audio/ep5.mp3"
    assert enclosure_item.metrics["duration_seconds"] == 643
    assert enclosure_item.metrics["long_form"] is False


def test_non_podcast_surface_stays_post_kind():
    """The podcast marking applies only on surface='podcasts'."""
    adapter = RssAdapter("https://www.example.com/podcasts/creator-alpha",
                         surface="news",
                         opener=lambda url: _podcast_fixture_bytes(),
                         sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch(now="2026-12-01T08:00:00+00:00")
    assert len(packets) == 4
    assert all(p.kind == "post" for p in packets)
    assert all("podcast" not in p.metrics for p in packets)


def test_parse_duration_seconds():
    from rss import _parse_duration_seconds as parse

    assert parse("01:05:00") == 3900
    assert parse("45:00") == 2700
    assert parse("90") == 90
    assert parse("") is None
    assert parse("junk") is None
    assert parse("1:2:3:4") is None


def test_packet_ids_stable_across_processes(tmp_path):
    """Regression (live sweep 2026-12-06): packet_id used builtin hash(),
    which CPython salts per process, so a repeat CLI sweep minted new ids
    for the same entries and re-stored all 30 packets. IDs must be
    identical under different PYTHONHASHSEED values."""
    import json
    import subprocess
    import sys

    here = os.path.dirname(os.path.abspath(__file__))
    slice_dir = os.path.dirname(here)
    src_dir = os.path.normpath(os.path.join(slice_dir, "..", "..", "src"))
    fixture = os.path.join(FIXTURES, "sample_rss.xml")
    probe = tmp_path / "probe_ids.py"
    probe.write_text(
        "import sys, json\n"
        f"sys.path.insert(0, {slice_dir!r})\n"
        f"sys.path.insert(0, {src_dir!r})\n"
        "from rss import RssAdapter\n"
        f"raw = open({fixture!r}, 'rb').read()\n"
        "a = RssAdapter('https://www.example.com/feed/alpha', surface='youtube',\n"
        "               opener=lambda url: raw, sleep=lambda s: None,\n"
        "               min_interval_s=0)\n"
        "print(json.dumps([p.packet_id for p in a.fetch("
        "now='2026-12-01T08:00:00+00:00')]))\n",
        encoding="utf-8",
    )
    ids = []
    for seed in ("0", "1"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        out = subprocess.run([sys.executable, str(probe)],
                             capture_output=True, text=True, env=env,
                             check=True)
        ids.append(out.stdout.strip())
    assert ids[0] == ids[1], f"ids differ across hash seeds: {ids}"
    parsed = json.loads(ids[0])
    assert len(parsed) == 2
    assert all(p.startswith("rss-") and len(p) == 14 for p in parsed)


def test_youtube_video_entries_are_clips_community_stays_post():
    """Option A (2026-12-06, Bushra's call): a YouTube RSS upload is a
    real video, so the adapter labels it kind="clip" at the source; a
    Community /post/ URL stays kind="post" and can never pass as a video
    receipt."""
    feed = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<feed xmlns="http://www.w3.org/2005/Atom">'
        b'<entry><id>yt:video:v1</id>'
        b'<title>Video one</title>'
        b'<link href="https://www.youtube.com/watch?v=v1"/>'
        b'<author><name>creator_alpha</name></author>'
        b'<published>2026-12-01T07:30:00+00:00</published></entry>'
        b'<entry><id>yt:video:s1</id>'
        b'<title>Short one</title>'
        b'<link href="https://www.youtube.com/shorts/s1"/>'
        b'<author><name>creator_alpha</name></author>'
        b'<published>2026-12-01T07:31:00+00:00</published></entry>'
        b'<entry><id>yt:post:c1</id>'
        b'<title>Community note</title>'
        b'<link href="https://www.youtube.com/post/c1"/>'
        b'<author><name>creator_alpha</name></author>'
        b'<published>2026-12-01T07:32:00+00:00</published></entry>'
        b'</feed>'
    )
    adapter = RssAdapter("https://www.youtube.com/feeds/videos.xml",
                         surface="youtube",
                         opener=lambda url: feed,
                         sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch(now="2026-12-01T08:00:00+00:00")
    by_url = {p.source_url: p.kind for p in packets}
    assert by_url["https://www.youtube.com/watch?v=v1"] == "clip"
    assert by_url["https://www.youtube.com/shorts/s1"] == "clip"
    assert by_url["https://www.youtube.com/post/c1"] == "post"


# --- FIX 5: published-date normalization to ISO-8601 at ingest ----------

def test_normalize_published_rfc2822():
    """RFC-2822 <pubDate> values become ISO-8601 UTC strings."""
    from rss import normalize_published

    assert normalize_published("Thu, 03 Dec 2026 06:41:12 GMT") == \
        "2026-12-03T06:41:12+00:00"
    # Date-only RFC-2822 (e.g. "Tue, 24 Feb 2026") -> midnight UTC.
    assert normalize_published("Tue, 24 Feb 2026") == \
        "2026-02-24T00:00:00+00:00"
    # Numeric zone offset is converted to UTC, not kept as-is.
    assert normalize_published("Thu, 03 Dec 2026 06:41:12 +0530") == \
        "2026-12-03T01:11:12+00:00"


def test_normalize_published_iso_passthrough():
    """Already-ISO Atom <published> values pass through unchanged."""
    from rss import normalize_published

    assert normalize_published("2026-12-01T07:30:00+00:00") == \
        "2026-12-01T07:30:00+00:00"
    assert normalize_published("2026-12-01T07:30:00Z") == \
        "2026-12-01T07:30:00+00:00"


def test_normalize_published_unparseable_kept_raw():
    """Unparseable values are returned unchanged — never a crash, never
    a dropped packet; the caller flags them instead."""
    from rss import normalize_published

    assert normalize_published("not a date") == "not a date"
    assert normalize_published("") == ""


def _rss_feed_bytes(pubdate: str) -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<rss version="2.0"><channel><title>News</title>'
        b'<item><title>Story one</title>'
        b'<link>https://www.example.com/story/1</link>'
        b'<pubDate>' + pubdate.encode("utf-8") + b'</pubDate>'
        b'</item></channel></rss>'
    )


def test_rss_ingest_normalizes_news_pubdate():
    """A news RSS item's RFC-2822 pubDate lands as ISO in metrics, with
    published_iso as the canonical key."""
    adapter = RssAdapter("https://www.example.com/feed/news",
                         surface="news",
                         opener=lambda url: _rss_feed_bytes(
                             "Thu, 03 Dec 2026 06:41:12 GMT"),
                         sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch(now="2026-12-06T08:00:00+00:00")
    assert len(packets) == 1
    assert packets[0].metrics["published"] == "2026-12-03T06:41:12+00:00"
    assert packets[0].metrics["published_iso"] == \
        "2026-12-03T06:41:12+00:00"
    assert "published_parse_failed" not in packets[0].metrics


def test_rss_ingest_unparseable_pubdate_keeps_packet():
    """A garbage pubDate never drops the packet: raw value is kept and
    the parse failure is flagged in metrics."""
    adapter = RssAdapter("https://www.example.com/feed/news",
                         surface="news",
                         opener=lambda url: _rss_feed_bytes("sometime-ish"),
                         sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch(now="2026-12-06T08:00:00+00:00")
    assert len(packets) == 1
    assert packets[0].metrics["published"] == "sometime-ish"
    assert packets[0].metrics["published_parse_failed"] is True
    assert "published_iso" not in packets[0].metrics


def test_backfill_normalizes_store_copy(tmp_path):
    """backfill_published rewrites a store copy: RFC rows become ISO,
    ISO rows are untouched, unparseable rows are flagged, counts are
    reported. Fixture rows only — never the live store."""
    import json

    from rss import backfill_published

    rows = [
        {"packet_id": "rss-0000000001", "platform": "news",
         "metrics": {"published": "Thu, 03 Dec 2026 06:41:12 GMT"}},
        {"packet_id": "rss-0000000002", "platform": "news",
         "metrics": {"published": "Tue, 24 Feb 2026"}},
        {"packet_id": "rss-0000000003", "platform": "youtube",
         "metrics": {"published": "2026-07-06T04:16:57+00:00"}},
        {"packet_id": "rss-0000000004", "platform": "news",
         "metrics": {"published": "not a date"}},
        {"packet_id": "rss-0000000005", "platform": "news",
         "metrics": {}},
    ]
    store = tmp_path / "packets.jsonl"
    store.write_text("\n".join(json.dumps(r) for r in rows) + "\n",
                     encoding="utf-8")
    counts = backfill_published(tmp_path)
    assert counts["total"] == 5
    assert counts["rfc_before"] == 2
    assert counts["normalized"] == 2
    assert counts["already_iso"] == 1
    assert counts["parse_failed"] == 1
    assert counts["no_date"] == 1
    assert len(counts["examples"]) == 2
    assert counts["failed_examples"][0][0] == "rss-0000000004"
    after = [json.loads(line) for line in
             store.read_text(encoding="utf-8").splitlines()]
    assert after[0]["metrics"]["published"] == "2026-12-03T06:41:12+00:00"
    assert after[0]["metrics"]["published_iso"] == \
        "2026-12-03T06:41:12+00:00"
    assert after[1]["metrics"]["published"] == "2026-02-24T00:00:00+00:00"
    assert after[2]["metrics"]["published"] == "2026-07-06T04:16:57+00:00"
    assert "published_iso" not in after[2]["metrics"]
    assert after[3]["metrics"]["published"] == "not a date"
    assert after[3]["metrics"]["published_parse_failed"] is True
    assert after[4]["metrics"] == {}


def test_backfill_dry_run_writes_nothing(tmp_path):
    """--dry-run equivalent: counts are computed but the file is not
    rewritten."""
    import json

    from rss import backfill_published

    store = tmp_path / "packets.jsonl"
    store.write_text(
        json.dumps({"packet_id": "rss-0000000001", "platform": "news",
                    "metrics": {"published":
                                "Thu, 03 Dec 2026 06:41:12 GMT"}}) + "\n",
        encoding="utf-8")
    counts = backfill_published(tmp_path, dry_run=True)
    assert counts["normalized"] == 1
    assert "Thu, 03 Dec 2026" in store.read_text(encoding="utf-8")
