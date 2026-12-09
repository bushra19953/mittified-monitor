"""YouTube comments collector tests (tasks 49/51/78, yt-dlp adapter).

Fixture data only — no network, no real handles (fake handles
``@commenter_one`` / ``@commenter_two``), no real video or comment
IDs. The yt-dlp backend is a fake factory: it records the options
dicts the adapter passes and answers from canned dicts shaped like
real yt-dlp ``getcomments`` output.
"""

import json
import os

import pytest

from mittified_monitor.core.models import AssetPacket
from sweep import SweepRunner
from youtube_comments import (
    DEFAULT_MAX_COMMENTS_PER_VIDEO,
    DEFAULT_MAX_VIDEOS,
    YoutubeCommentsAdapter,
    comment_to_packet,
    is_login_wall_error,
    video_id_from_url,
    video_ids_from_store,
)
import youtube_comments as yt_comments_mod

NOW = "2026-12-06T06:00:00+00:00"

VID_A = "AAA111AAA11"
VID_B = "BBB222BBB22"
VID_C = "CCC333CCC33"
URL_A = f"https://www.youtube.com/watch?v={VID_A}"
URL_B = f"https://www.youtube.com/watch?v={VID_B}"
URL_C = f"https://www.youtube.com/watch?v={VID_C}"

# Canned yt-dlp comment shapes (fake handles / ids, real field names).
COMMENT_TOP = {
    "id": "UgzFakeTopLevel0001",
    "text": "First fake comment text",
    "author": "@commenter_one",
    "author_id": "UCfake0001",
    "timestamp": 1765000000,  # 2025-12-06T05:46:40Z
    "like_count": 12,
    "parent": "root",
}
COMMENT_REPLY = {
    "id": "UgzFakeReply0002",
    "text": "Reply text here",
    "author": "@commenter_two",
    "author_id": "UCfake0002",
    "timestamp": 1765000100,
    "like_count": 3,
    "parent": "UgzFakeTopLevel0001",
}
COMMENT_BAD = {"id": "UgzFakeBad0003", "text": "", "author": "@commenter_x"}

INFO_A = {
    "id": VID_A,
    "title": "Fake video A",
    "comment_count": 3,
    "comments": [COMMENT_TOP, COMMENT_REPLY, COMMENT_BAD],
}
INFO_EMPTY = {
    "id": VID_B,
    "title": "Fake video B (comments disabled)",
    "comment_count": 0,
    "comments": [],
}
INFO_NO_COMMENTS_KEY = {"id": VID_C, "title": "Fake video C"}


class FakeYtDlp:
    """Fake yt-dlp YoutubeDL: answers from a url -> dict-or-exception map."""

    def __init__(self, routes):
        self.routes = routes

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=False):
        route = self.routes.get(url)
        if isinstance(route, Exception):
            raise route
        if route is None:
            raise RuntimeError(f"unexpected url in fake backend: {url}")
        return route


def _make_factory(routes, opts_seen):
    """Factory returning a FakeYtDlp; records every opts dict passed."""
    def factory(opts):
        opts_seen.append(dict(opts))
        return FakeYtDlp(routes)
    return factory


@pytest.fixture(autouse=True)
def _reset_host_clock():
    yt_comments_mod._HOST_LAST_FETCH.clear()
    yield
    yt_comments_mod._HOST_LAST_FETCH.clear()


# --- packet mapping -------------------------------------------------------

def test_comment_to_packet_maps_real_fields():
    packet = comment_to_packet(COMMENT_TOP, video_id=VID_A, now=NOW)
    assert isinstance(packet, AssetPacket)
    assert packet.packet_id == f"youtube-comment-{VID_A}-UgzFakeTopLevel0001"
    assert packet.platform == "youtube"
    assert packet.kind == "comment"
    assert packet.creator_handle == "@commenter_one"
    assert packet.source_url == f"{URL_A}&lc=UgzFakeTopLevel0001"
    assert packet.captured_at == NOW
    assert packet.text == "First fake comment text"
    # The comment's own publish time is the posted date (fetch date is
    # never a posted date).
    assert packet.metrics["published"] == "2025-12-06T05:46:40+00:00"
    assert packet.metrics["video_id"] == VID_A
    assert packet.metrics["like_count"] == 12
    assert packet.metrics["author_id"] == "UCfake0001"
    assert packet.metrics["is_reply"] is False
    assert "parent_comment_id" not in packet.metrics


def test_comment_to_packet_marks_replies_with_parent():
    packet = comment_to_packet(COMMENT_REPLY, video_id=VID_A, now=NOW)
    assert packet is not None
    assert packet.metrics["is_reply"] is True
    assert packet.metrics["parent_comment_id"] == "UgzFakeTopLevel0001"


def test_comment_to_packet_rejects_unusable_comments():
    assert comment_to_packet({}, video_id=VID_A, now=NOW) is None
    assert comment_to_packet(None, video_id=VID_A, now=NOW) is None
    assert comment_to_packet(
        {"id": "x", "author": "@a"}, video_id=VID_A, now=NOW) is None
    assert comment_to_packet(
        {"id": "x", "text": "t"}, video_id=VID_A, now=NOW) is None
    assert comment_to_packet(
        {"author": "@a", "text": "t"}, video_id=VID_A, now=NOW) is None
    bad_ts = dict(COMMENT_TOP, timestamp="not-a-number")
    packet = comment_to_packet(bad_ts, video_id=VID_A, now=NOW)
    assert packet is not None
    assert packet.metrics["published"] is None


# --- video id extraction --------------------------------------------------

def test_video_id_from_url():
    assert video_id_from_url(URL_A) == VID_A
    assert video_id_from_url(
        f"https://www.youtube.com/shorts/{VID_A}") == VID_A
    assert video_id_from_url(f"https://youtu.be/{VID_A}") == VID_A
    assert video_id_from_url(
        f"https://www.youtube.com/live/{VID_A}") == VID_A
    assert video_id_from_url(
        f"https://www.youtube.com/embed/{VID_A}") == VID_A
    with pytest.raises(ValueError):
        video_id_from_url("https://www.youtube.com/")
    with pytest.raises(ValueError):
        video_id_from_url("not a url")


# --- store ids ------------------------------------------------------------

def test_video_ids_from_store_reads_youtube_only(tmp_path):
    rows = [
        {"platform": "youtube",
         "source_url": f"https://www.youtube.com/watch?v={VID_A}"},
        {"platform": "youtube",
         "source_url": f"https://www.youtube.com/shorts/{VID_B}"},
        {"platform": "youtube",
         "source_url": f"https://www.youtube.com/watch?v={VID_A}"},  # dup
        {"platform": "tiktok", "source_url": "https://www.tiktok.com/x"},
        {"platform": "youtube", "source_url": "https://example.com/no-id"},
        {"platform": "youtube", "source_url": ""},
    ]
    with open(os.path.join(str(tmp_path), "packets.jsonl"), "w",
              encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
        f.write("not json\n")
    assert video_ids_from_store(str(tmp_path)) == [VID_A, VID_B]


def test_video_ids_from_store_missing_store_is_empty(tmp_path):
    assert video_ids_from_store(str(tmp_path)) == []


# --- login-wall detection -------------------------------------------------

def test_is_login_wall_error():
    assert is_login_wall_error(RuntimeError(
        "ERROR: [youtube] Sign in to confirm you're not a bot"))
    assert is_login_wall_error(RuntimeError("Please sign in to view"))
    assert is_login_wall_error(RuntimeError("captcha challenge page"))
    assert is_login_wall_error(RuntimeError(
        "Unable to download webpage: HTTP Error 429: Too Many Requests"))
    assert is_login_wall_error(RuntimeError("HTTP Error 403: Forbidden"))
    assert not is_login_wall_error(RuntimeError("network timeout"))
    assert not is_login_wall_error(RuntimeError("video unavailable"))
    # Disabled comments are a normal per-video outcome, not a block.
    assert not is_login_wall_error(RuntimeError(
        "Comments are turned off for this video"))


# --- adapter --------------------------------------------------------------

def _routes(fail_c=None):
    routes = {URL_A: INFO_A, URL_B: INFO_EMPTY, URL_C: INFO_NO_COMMENTS_KEY}
    if fail_c is not None:
        routes[URL_C] = fail_c
    return routes


def test_poll_collects_comments_and_counts_outcomes():
    opts_seen = []
    adapter = YoutubeCommentsAdapter(
        video_ids=[VID_A, VID_B, VID_C],
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    packets = adapter.poll(ctx=None)
    assert [p.packet_id for p in packets] == [
        f"youtube-comment-{VID_A}-UgzFakeTopLevel0001",
        f"youtube-comment-{VID_A}-UgzFakeReply0002"]
    assert all(p.platform == "youtube" and p.kind == "comment"
               for p in packets)
    # Empty-text comment skipped; disabled/empty videos counted, not fatal.
    assert adapter.skipped == 1
    assert adapter.videos_ok == 1
    assert adapter.videos_no_comments == 2
    assert adapter.videos_failed == 0


def test_poll_respects_per_video_cap():
    opts_seen = []
    many = [dict(COMMENT_TOP, id=f"UgzFake{i:04d}") for i in range(5)]
    info = {"id": VID_A, "comments": many}
    adapter = YoutubeCommentsAdapter(
        video_ids=[VID_A],
        max_comments_per_video=2,
        ytdlp_factory=_make_factory({URL_A: info}, opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    packets = adapter.poll(ctx=None)
    assert len(packets) == 2
    # The cap is also passed to yt-dlp so the fetch itself stays bounded.
    assert opts_seen[0]["extractor_args"]["youtube"]["max_comments"] == ["2"]


def test_poll_passes_no_auth_options_to_ytdlp():
    opts_seen = []
    adapter = YoutubeCommentsAdapter(
        video_ids=[VID_A],
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    adapter.poll(ctx=None)
    assert opts_seen, "adapter must call the yt-dlp factory"
    forbidden = {"cookiefile", "cookies", "username", "password",
                 "proxy", "impersonate", "impersonate_target"}
    for opts in opts_seen:
        assert not (set(opts) & forbidden), f"auth option leaked: {opts}"
        assert opts.get("skip_download") is True  # metadata only, no bytes
        assert opts.get("getcomments") is True
        assert opts["extractor_args"]["youtube"]["comment_sort"] == ["new"]


def test_poll_login_wall_raises_as_blocked():
    opts_seen = []
    adapter = YoutubeCommentsAdapter(
        video_ids=[VID_A],
        ytdlp_factory=_make_factory(
            _routes(fail_c=None) | {URL_A: RuntimeError(
                "Sign in to confirm you're not a bot")},
            opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    with pytest.raises(RuntimeError, match="login wall"):
        adapter.poll(ctx=None)


def test_poll_single_walled_video_does_not_abort_pass():
    """2026-12-06 live finding: one bot-challenged video (Ur76POWM9YY)
    aborted a whole data_live pass. A wall on one video now skips just
    that video; the other videos' comments still flow."""
    opts_seen = []
    adapter = YoutubeCommentsAdapter(
        video_ids=[VID_A, VID_C],
        ytdlp_factory=_make_factory(
            _routes(fail_c=RuntimeError(
                "Sign in to confirm you're not a bot")),
            opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    packets = adapter.poll(ctx=None)
    assert len(packets) == 2  # video A's comments still collected
    assert adapter.videos_login_walled == 1
    assert adapter.videos_ok == 1


def test_poll_all_walled_raises_as_systematic():
    opts_seen = []
    adapter = YoutubeCommentsAdapter(
        video_ids=[VID_A, VID_C],
        ytdlp_factory=_make_factory(
            _routes(fail_c=RuntimeError(
                "Sign in to confirm you're not a bot"))
            | {URL_A: RuntimeError(
                "Sign in to confirm you're not a bot")},
            opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    with pytest.raises(RuntimeError, match="systematic login wall"):
        adapter.poll(ctx=None)
    assert adapter.videos_login_walled == 2


def test_poll_plain_failure_is_skipped_not_fatal():
    opts_seen = []
    adapter = YoutubeCommentsAdapter(
        video_ids=[VID_A, VID_C],
        ytdlp_factory=_make_factory(
            _routes(fail_c=RuntimeError("network timeout")), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    packets = adapter.poll(ctx=None)
    assert len(packets) == 2  # video A still collected
    assert adapter.videos_failed == 1


def test_poll_enforces_pacing_between_calls():
    sleeps = []
    opts_seen = []
    adapter = YoutubeCommentsAdapter(
        video_ids=[VID_A, VID_B],
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=sleeps.append,
        min_interval_s=2.0,
    )
    adapter.poll(ctx=None)
    assert sleeps, "adapter must sleep between youtube.com requests"
    assert all(s > 0 for s in sleeps)


def test_poll_reads_video_ids_from_store_when_none_given(tmp_path):
    rows = [{"platform": "youtube",
             "source_url": f"https://www.youtube.com/watch?v={VID_A}",
             "captured_at": NOW}]
    with open(os.path.join(str(tmp_path), "packets.jsonl"), "w",
              encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    opts_seen = []

    class Ctx:
        now = NOW
        data_dir = str(tmp_path)

    adapter = YoutubeCommentsAdapter(
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    packets = adapter.poll(ctx=Ctx())
    assert len(packets) == 2
    assert packets[0].captured_at == NOW


def test_poll_uses_ctx_now_for_capture_time():
    opts_seen = []

    class Ctx:
        now = NOW

    adapter = YoutubeCommentsAdapter(
        video_ids=[VID_A],
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    packets = adapter.poll(ctx=Ctx())
    assert packets and packets[0].captured_at == NOW


def test_defaults_cover_task_78_first_50_and_live_store_size():
    assert DEFAULT_MAX_COMMENTS_PER_VIDEO == 50
    assert DEFAULT_MAX_VIDEOS == 30


# --- egress CA / system certs (DEFECT A) ----------------------------------
# Same stale-certifi treatment as tiktok.py: yt-dlp's Requests handler
# trusts certifi ONLY and ignores the env CA bundle, so after an
# egress CA rotation the comments leg fails with
# CERTIFICATE_VERIFY_FAILED. The adapter passes yt-dlp's ``no-certifi``
# compat option whenever an env CA bundle exists, switching yt-dlp to
# the system default certs. Verification is never disabled: no
# ``nocheckcertificate`` anywhere. Fixtures only — the fake factory
# records the opts; no network.

_CA_VARS = ("SSL_CERT_FILE", "CURL_CA_BUNDLE", "REQUESTS_CA_BUNDLE")


def _clear_ca_env(monkeypatch):
    for var in _CA_VARS:
        monkeypatch.delenv(var, raising=False)


def test_poll_passes_no_certifi_when_env_ca_bundle_present(
        tmp_path, monkeypatch):
    bundle = tmp_path / "ca-bundle.pem"
    bundle.write_text("x")
    _clear_ca_env(monkeypatch)
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
    opts_seen = []
    adapter = YoutubeCommentsAdapter(
        video_ids=[VID_A],
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    adapter.poll(ctx=None)
    assert opts_seen, "adapter must call the yt-dlp factory"
    for opts in opts_seen:
        assert opts.get("compat_opts") == {"no-certifi"}
        assert "nocheckcertificate" not in opts  # verification stays ON


def test_poll_keeps_certifi_default_without_env_ca_bundle(monkeypatch):
    _clear_ca_env(monkeypatch)
    opts_seen = []
    adapter = YoutubeCommentsAdapter(
        video_ids=[VID_A],
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    adapter.poll(ctx=None)
    assert opts_seen, "adapter must call the yt-dlp factory"
    for opts in opts_seen:
        assert "compat_opts" not in opts  # Windows behaviour unchanged
        assert "nocheckcertificate" not in opts


# --- runner integration ---------------------------------------------------

def _read_jsonl(base, name):
    path = os.path.join(base, f"{name}.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_runner_stores_comment_packets(tmp_path):
    opts_seen = []
    adapter = YoutubeCommentsAdapter(
        video_ids=[VID_A, VID_B],
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    report = SweepRunner(base=str(tmp_path)).run([adapter], now=NOW)
    assert report.total_packets == 2
    assert report.failed_surfaces == []
    assert report.blocked == 0  # attribution gate accepts comment packets
    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 2
    assert {p["platform"] for p in stored} == {"youtube"}
    assert {p["kind"] for p in stored} == {"comment"}
    assert all(p["source_url"].startswith("https://www.youtube.com/watch?v=")
               and "&lc=" in p["source_url"] for p in stored)
    assert all(p["creator_handle"] and p["captured_at"] for p in stored)
    # Repeat pass dedupes on packet_id (task 18).
    report2 = SweepRunner(base=str(tmp_path)).run([adapter], now=NOW)
    assert report2.total_packets == 0
    assert report2.duplicates == 2


# --- freshness + cap (2026-12-09) ------------------------------------------

def _store_rows(tmp_path, rows):
    with open(os.path.join(str(tmp_path), "packets.jsonl"), "w",
              encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")


def test_video_ids_from_store_fresh_only_newest_first(tmp_path):
    """With a sweep time, only videos captured within the window are
    returned, newest first; stale and undatable rows are excluded."""
    rows = [
        {"platform": "youtube", "source_url": URL_A,
         "captured_at": "2026-12-06T05:00:00+00:00"},  # 1h before NOW
        {"platform": "youtube", "source_url": URL_B,
         "captured_at": "2026-12-05T10:00:00+00:00"},  # 20h before NOW
        {"platform": "youtube", "source_url": URL_C,
         "captured_at": "2026-12-04T06:00:00+00:00"},  # 48h: stale
        {"platform": "youtube", "source_url": URL_A,
         "captured_at": "2026-12-06T05:00:00+00:00"},  # duplicate id
        {"platform": "youtube",
         "source_url": "https://www.youtube.com/watch?v=DDD444DDD44"},
        # no captured_at: undatable, excluded when filtering
    ]
    _store_rows(tmp_path, rows)
    assert video_ids_from_store(str(tmp_path), now=NOW) == [VID_A, VID_B]
    # Legacy no-now call still returns every id, first-seen order.
    assert video_ids_from_store(str(tmp_path)) == [
        VID_A, VID_B, VID_C, "DDD444DDD44"]


def test_video_ids_from_store_cap_after_dedupe(tmp_path):
    rows = [
        {"platform": "youtube", "source_url": URL_A,
         "captured_at": "2026-12-06T05:00:00+00:00"},
        {"platform": "youtube", "source_url": URL_B,
         "captured_at": "2026-12-06T01:00:00+00:00"},
        {"platform": "youtube", "source_url": URL_C,
         "captured_at": "2026-12-05T10:00:00+00:00"},
    ]
    _store_rows(tmp_path, rows)
    assert video_ids_from_store(
        str(tmp_path), now=NOW, max_items=2) == [VID_A, VID_B]


def test_poll_attempts_only_fresh_videos(tmp_path):
    """Polling from the store must not touch the stale video: the
    fake backend only routes the fresh URL, so a fetch of the stale
    one would surface as videos_failed."""
    rows = [
        {"platform": "youtube", "source_url": URL_A,
         "captured_at": "2026-12-06T05:00:00+00:00"},  # fresh
        {"platform": "youtube", "source_url": URL_C,
         "captured_at": "2026-12-04T06:00:00+00:00"},  # stale
    ]
    _store_rows(tmp_path, rows)
    opts_seen = []

    class Ctx:
        now = NOW
        data_dir = str(tmp_path)

    adapter = YoutubeCommentsAdapter(
        ytdlp_factory=_make_factory({URL_A: INFO_A}, opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    packets = adapter.poll(ctx=Ctx())
    assert len(packets) == 2  # INFO_A's two valid comments
    assert adapter.videos_failed == 0
    assert adapter.videos_ok == 1
