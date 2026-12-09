"""TikTok comments adapter tests (tasks 49-54).

Fixture data only — no network, no real video IDs (fake ids
``111...`` / ``222...``), no real handles. The comment-list API is a
fake opener: it records every urllib Request it receives and answers
from canned dicts shaped like the real API envelope (real field
names: cid, aweme_id, text, create_time, digg_count,
reply_comment_total, user.unique_id / nickname, status_code,
has_more, cursor, total).
"""

import configparser
import json
import os
import urllib.parse
import urllib.request

import pytest

from mittified_monitor.core.models import AssetPacket
from sweep import SweepRunner
from tiktok_comments import (
    DEFAULT_MAX_COMMENTS_PER_VIDEO,
    TikTokCommentsAdapter,
    comment_to_packet,
    comments_from_config,
    video_id_from_url,
    videos_from_clip_packets,
)
import tiktok_comments as tc_mod

NOW = "2026-12-06T06:00:00+00:00"
VID_A = "1111111111111111111"
VID_B = "2222222222222222222"
URL_A = f"https://www.tiktok.com/@creator_alpha/video/{VID_A}"
URL_B = f"https://www.tiktok.com/@creator_beta/video/{VID_B}"


def _comment(cid, video_id, handle, nickname, text, likes=10,
             replies=0, ts=1764547200):
    return {
        "cid": cid,
        "aweme_id": video_id,
        "text": text,
        "create_time": ts,
        "digg_count": likes,
        "reply_comment_total": replies,
        "user": {"unique_id": handle, "nickname": nickname},
    }


COMMENT_A1 = _comment("9000000000000000001", VID_A, "commenter_one",
                      "Commenter One", "views k liye ye sab kar raha hai",
                      likes=306, replies=45, ts=1763491926)
COMMENT_A2 = _comment("9000000000000000002", VID_A, "commenter_two",
                      "Commenter Two", "suboot dikhao phir manenge",
                      likes=1, replies=0, ts=1764907530)
COMMENT_A3 = _comment("9000000000000000003", VID_A, "commenter_three",
                      "Commenter Three", "fake video hai ye",
                      likes=0, replies=2, ts=1764906930)
COMMENT_B1 = _comment("9000000000000000004", VID_B, "commenter_four",
                      "Commenter Four", "justice for creator_beta",
                      likes=956, replies=19, ts=1754366400)


def _page(comments, has_more=False, cursor=0, status_code=0):
    return {
        "status_code": status_code,
        "status_msg": "",
        "has_more": 1 if has_more else 0,
        "cursor": cursor,
        "total": len(comments),
        "comments": comments,
    }


class FakeOpener:
    """Fake comment-list API: answers from a (video_id, cursor) map."""

    def __init__(self, pages, error=None):
        self.pages = pages  # {(video_id, cursor): dict-or-Exception}
        self.error = error
        self.requests = []  # urllib Request objects received

    def __call__(self, request):
        self.requests.append(request)
        if isinstance(self.error, Exception):
            raise self.error
        query = urllib.parse.urlparse(request.full_url).query
        params = urllib.parse.parse_qs(query)
        video_id = params.get("aweme_id", [""])[0]
        cursor = int(params.get("cursor", ["0"])[0])
        route = self.pages.get((video_id, cursor))
        if isinstance(route, Exception):
            raise route
        if route is None:
            raise RuntimeError(
                f"unexpected api call in fake opener: {video_id}@{cursor}")
        return route


@pytest.fixture(autouse=True)
def _reset_host_clock():
    tc_mod._SHARED_HOST_CLOCK.clear()
    yield
    tc_mod._SHARED_HOST_CLOCK.clear()


# --- packet mapping -------------------------------------------------------

def test_comment_to_packet_maps_real_fields():
    packet = comment_to_packet(COMMENT_A1, VID_A, URL_A, now=NOW)
    assert isinstance(packet, AssetPacket)
    assert packet.packet_id == "tiktok-comment-9000000000000000001"
    assert packet.platform == "tiktok"
    assert packet.kind == "comment"
    assert packet.creator_handle == "@commenter_one"
    assert packet.source_url == URL_A + "#comment-9000000000000000001"
    assert packet.captured_at == NOW
    assert packet.text == "views k liye ye sab kar raha hai"
    assert packet.metrics["published"] == "2025-11-18T18:52:06+00:00"
    assert packet.metrics["like_count"] == 306
    assert packet.metrics["reply_count"] == 45
    assert packet.metrics["video_id"] == VID_A
    assert packet.metrics["comment_id"] == "9000000000000000001"
    assert packet.metrics["author_nickname"] == "Commenter One"


def test_comment_to_packet_rejects_unusable_comments():
    assert comment_to_packet({}, VID_A, URL_A, now=NOW) is None
    assert comment_to_packet(None, VID_A, URL_A, now=NOW) is None
    # Wrong video id: the endpoint does not validate ids, so the
    # adapter must drop cross-video comments itself.
    assert comment_to_packet(
        _comment("9000000000000000009", VID_B, "someone", "Someone",
                 "stray comment"), VID_A, URL_A, now=NOW) is None
    # Empty text / missing commenter / missing cid are unusable.
    assert comment_to_packet(
        _comment("9000000000000000009", VID_A, "someone", "Someone", "  "),
        VID_A, URL_A, now=NOW) is None
    assert comment_to_packet(
        _comment("9000000000000000009", VID_A, "", "Someone", "text"),
        VID_A, URL_A, now=NOW) is None
    assert comment_to_packet(
        dict(COMMENT_A1, cid=""), VID_A, URL_A, now=NOW) is None
    bad_ts = dict(COMMENT_A1, create_time="not-a-number")
    packet = comment_to_packet(bad_ts, VID_A, URL_A, now=NOW)
    assert packet is not None
    assert packet.metrics["published"] is None


def test_video_id_from_url():
    assert video_id_from_url(URL_A) == VID_A
    assert video_id_from_url("https://www.tiktok.com/@x/video/123") == "123"
    assert video_id_from_url("https://www.tiktok.com/@x") == ""
    assert video_id_from_url("") == ""


def test_videos_from_clip_packets_filters_and_dedupes():
    clip_a = AssetPacket(
        packet_id=f"tiktok-{VID_A}", source_url=URL_A,
        captured_at=NOW, creator_handle="@creator_alpha",
        platform="tiktok", kind="clip", text="caption")
    clip_b = AssetPacket(
        packet_id=f"tiktok-{VID_B}", source_url=URL_B,
        captured_at=NOW, creator_handle="@creator_beta",
        platform="tiktok", kind="clip", text="caption")
    other = AssetPacket(
        packet_id="x-1", source_url="https://x.com/a/status/1",
        captured_at=NOW, creator_handle="@someone",
        platform="x", kind="post", text="post")
    comment = AssetPacket(
        packet_id="tiktok-comment-1", source_url=URL_A + "#comment-1",
        captured_at=NOW, creator_handle="@commenter_one",
        platform="tiktok", kind="comment", text="hi")
    videos = videos_from_clip_packets(
        [clip_a, clip_b, clip_a, other, comment])
    assert videos == [
        {"video_id": VID_A, "uploader": "creator_alpha", "url": URL_A},
        {"video_id": VID_B, "uploader": "creator_beta", "url": URL_B},
    ]
    assert videos_from_clip_packets([]) == []
    assert videos_from_clip_packets([other]) == []


# --- config ---------------------------------------------------------------

def _cfg(text):
    cfg = configparser.ConfigParser()
    cfg.read_string(text)
    return cfg


def test_comments_from_config_defaults():
    assert comments_from_config(None) == (True, 50)
    assert comments_from_config(_cfg("[other]\nx = 1\n")) == (True, 50)
    assert comments_from_config(_cfg("[tiktok]\n")) == (True, 50)


def test_comments_from_config_parses_values():
    cfg = _cfg("[tiktok]\ncomments_enabled = false\ncomments_per_video = 25\n")
    assert comments_from_config(cfg) == (False, 25)
    cfg = _cfg("[tiktok]\ncomments_enabled = yes\ncomments_per_video = 10\n")
    assert comments_from_config(cfg) == (True, 10)


def test_comments_from_config_nonpositive_cap_disables():
    cfg = _cfg("[tiktok]\ncomments_per_video = 0\n")
    enabled, per = comments_from_config(cfg)
    assert enabled is False
    assert per == DEFAULT_MAX_COMMENTS_PER_VIDEO


# --- adapter --------------------------------------------------------------

def _videos():
    return [
        {"video_id": VID_A, "uploader": "creator_alpha", "url": URL_A},
        {"video_id": VID_B, "uploader": "creator_beta", "url": URL_B},
    ]


def test_poll_collects_comments_per_video():
    opener = FakeOpener({
        (VID_A, 0): _page([COMMENT_A1, COMMENT_A2, COMMENT_A3]),
        (VID_B, 0): _page([COMMENT_B1]),
    })
    adapter = TikTokCommentsAdapter(
        videos=_videos(), opener=opener, sleep=lambda s: None,
        min_interval_s=0)
    packets = adapter.poll(ctx=None)
    assert [p.packet_id for p in packets] == [
        "tiktok-comment-9000000000000000001",
        "tiktok-comment-9000000000000000002",
        "tiktok-comment-9000000000000000003",
        "tiktok-comment-9000000000000000004",
    ]
    assert all(p.platform == "tiktok" and p.kind == "comment"
               for p in packets)
    assert adapter.skipped_videos == []


def test_poll_paginates_with_cursor_until_cap():
    opener = FakeOpener({
        (VID_A, 0): _page([COMMENT_A1, COMMENT_A2], has_more=True,
                          cursor=2),
        (VID_A, 2): _page([COMMENT_A3], has_more=False, cursor=3),
        (VID_B, 0): _page([COMMENT_B1]),
    })
    adapter = TikTokCommentsAdapter(
        videos=_videos(), max_comments_per_video=2,
        opener=opener, sleep=lambda s: None, min_interval_s=0)
    packets = adapter.poll(ctx=None)
    # Cap is per video: 2 from A (page 1 fills the cap, page 2 never
    # fetched for A) + 1 from B.
    assert [p.packet_id for p in packets] == [
        "tiktok-comment-9000000000000000001",
        "tiktok-comment-9000000000000000002",
        "tiktok-comment-9000000000000000004",
    ]
    cursors_a = [urllib.parse.parse_qs(
        urllib.parse.urlparse(r.full_url).query)["cursor"][0]
        for r in opener.requests
        if VID_A in r.full_url]
    assert cursors_a == ["0"]  # cap hit on page 1: no page 2 for A


def test_poll_paginates_across_pages_when_under_cap():
    opener = FakeOpener({
        (VID_A, 0): _page([COMMENT_A1], has_more=True, cursor=1),
        (VID_A, 1): _page([COMMENT_A2, COMMENT_A3], has_more=False,
                          cursor=3),
        (VID_B, 0): _page([COMMENT_B1]),
    })
    adapter = TikTokCommentsAdapter(
        videos=_videos(), opener=opener, sleep=lambda s: None,
        min_interval_s=0)
    packets = adapter.poll(ctx=None)
    assert len(packets) == 4
    assert packets[1].packet_id == "tiktok-comment-9000000000000000002"


def test_poll_sends_no_auth_headers():
    opener = FakeOpener({
        (VID_A, 0): _page([COMMENT_A1]),
        (VID_B, 0): _page([COMMENT_B1]),
    })
    adapter = TikTokCommentsAdapter(
        videos=_videos(), opener=opener, sleep=lambda s: None,
        min_interval_s=0)
    adapter.poll(ctx=None)
    assert opener.requests, "adapter must call the opener"
    for req in opener.requests:
        assert req.full_url.startswith(
            "https://www.tiktok.com/api/comment/list/?")
        assert "aweme_id=" in req.full_url
        assert "count=" in req.full_url
        headers = {k.lower(): v for k, v in req.header_items()}
        assert "cookie" not in headers
        assert "authorization" not in headers
        assert "msToken" not in req.full_url
        assert "X-Bogus" not in req.full_url


def test_poll_skips_failed_video_but_keeps_others():
    opener = FakeOpener({
        (VID_A, 0): RuntimeError("HTTP Error 429"),
        (VID_B, 0): _page([COMMENT_B1]),
    })
    adapter = TikTokCommentsAdapter(
        videos=_videos(), opener=opener, sleep=lambda s: None,
        min_interval_s=0)
    packets = adapter.poll(ctx=None)
    assert [p.packet_id for p in packets] == [
        "tiktok-comment-9000000000000000004"]
    assert adapter.skipped_videos == [VID_A]
    assert adapter.last_errors and VID_A in adapter.last_errors[0]


def test_poll_nonzero_api_status_is_a_per_video_failure():
    opener = FakeOpener({
        (VID_A, 0): _page([], status_code=10201),
        (VID_B, 0): _page([COMMENT_B1]),
    })
    adapter = TikTokCommentsAdapter(
        videos=_videos(), opener=opener, sleep=lambda s: None,
        min_interval_s=0)
    packets = adapter.poll(ctx=None)
    assert len(packets) == 1
    assert adapter.skipped_videos == [VID_A]


def test_poll_all_videos_failed_raises():
    opener = FakeOpener({}, error=RuntimeError("HTTP Error 503"))
    adapter = TikTokCommentsAdapter(
        videos=_videos(), opener=opener, sleep=lambda s: None,
        min_interval_s=0)
    with pytest.raises(RuntimeError, match="all videos failed"):
        adapter.poll(ctx=None)


def test_poll_enforces_pacing_between_calls():
    sleeps = []
    opener = FakeOpener({
        (VID_A, 0): _page([COMMENT_A1]),
        (VID_B, 0): _page([COMMENT_B1]),
    })
    adapter = TikTokCommentsAdapter(
        videos=_videos(), opener=opener, sleep=sleeps.append,
        min_interval_s=2.0)
    adapter.poll(ctx=None)
    assert sleeps, "adapter must sleep between tiktok.com requests"
    assert all(s > 0 for s in sleeps)


def test_poll_uses_ctx_now_for_capture_time():
    opener = FakeOpener({
        (VID_A, 0): _page([COMMENT_A1]),
        (VID_B, 0): _page([COMMENT_B1]),
    })

    class Ctx:
        now = NOW

    adapter = TikTokCommentsAdapter(
        videos=_videos(), opener=opener, sleep=lambda s: None,
        min_interval_s=0)
    packets = adapter.poll(ctx=Ctx())
    assert packets and packets[0].captured_at == NOW


# --- runner integration ---------------------------------------------------

def _read_jsonl(base, name):
    path = os.path.join(base, f"{name}.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_runner_stores_comment_packets(tmp_path):
    opener = FakeOpener({
        (VID_A, 0): _page([COMMENT_A1, COMMENT_A2]),
        (VID_B, 0): _page([COMMENT_B1]),
    })
    adapter = TikTokCommentsAdapter(
        videos=_videos(), opener=opener, sleep=lambda s: None,
        min_interval_s=0)
    report = SweepRunner(base=str(tmp_path)).run([adapter], now=NOW)
    assert report.total_packets == 3
    assert report.failed_surfaces == []
    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 3
    assert {p["platform"] for p in stored} == {"tiktok"}
    assert {p["kind"] for p in stored} == {"comment"}
    assert all(p["source_url"].startswith("https://www.tiktok.com/")
               for p in stored)
    assert all(p["creator_handle"] and p["captured_at"] for p in stored)
    # Repeat pass dedupes on packet_id (task 18).
    report2 = SweepRunner(base=str(tmp_path)).run([adapter], now=NOW)
    assert report2.total_packets == 0
    assert report2.duplicates == 3


# --- freshness + cap (2026-12-09) ------------------------------------------

def _fresh_clips():
    """TikTok clip packets around NOW (2026-12-06T06:00:00+00:00)."""
    base = "https://www.tiktok.com/@{}/video/{}"

    def clip(vid, handle, captured_at):
        return AssetPacket(
            packet_id=f"tiktok-{vid}", source_url=base.format(handle, vid),
            captured_at=captured_at, creator_handle=f"@{handle}",
            platform="tiktok", kind="clip", text="caption")

    return [
        clip(VID_A, "creator_alpha", "2026-12-06T05:00:00+00:00"),  # 1h
        clip(VID_B, "creator_beta", "2026-12-06T01:00:00+00:00"),  # 5h
        clip("3333333333333333333", "creator_gamma",
             "2026-12-05T10:00:00+00:00"),  # 20h
        clip("4444444444444444444", "creator_delta",
             "2026-12-04T06:00:00+00:00"),  # 48h: stale
        clip(VID_A, "creator_alpha", "2026-12-06T05:00:00+00:00"),  # dup
    ]


def test_videos_from_clip_packets_fresh_only_newest_first():
    """With a sweep time, only clips captured within the window are
    returned, newest first; the stale clip is excluded."""
    assert videos_from_clip_packets(_fresh_clips(), now=NOW) == [
        {"video_id": VID_A, "uploader": "creator_alpha", "url": URL_A},
        {"video_id": VID_B, "uploader": "creator_beta", "url": URL_B},
        {"video_id": "3333333333333333333", "uploader": "creator_gamma",
         "url": "https://www.tiktok.com/@creator_gamma/video/3333333333333333333"},
    ]
    # Legacy no-now call still returns every clip, first-seen order.
    assert [v["video_id"] for v in videos_from_clip_packets(
        _fresh_clips())] == [
        VID_A, VID_B, "3333333333333333333", "4444444444444444444"]


def test_videos_from_clip_packets_cap_after_dedupe():
    assert [v["video_id"] for v in videos_from_clip_packets(
        _fresh_clips(), now=NOW, max_items=2)] == [VID_A, VID_B]


def test_poll_caps_videos_at_max_videos():
    """The poll must not attempt more videos than max_videos, even
    when the list is longer — the old code polled every video given."""
    vids = [VID_A, VID_B, "3333333333333333333",
            "4444444444444444444", "5555555555555555555"]
    videos = [{"video_id": v, "uploader": f"creator_{i}",
               "url": f"https://www.tiktok.com/@creator_{i}/video/{v}"}
              for i, v in enumerate(vids)]
    pages = {}
    for v in vids:
        pages[(v, 0)] = _page([_comment(f"90000000000000000{v[-2:]}", v,
                                        "commenter_one", "Commenter One",
                                        "fresh comment")])
    opener = FakeOpener(pages)
    adapter = TikTokCommentsAdapter(
        videos=videos, max_videos=2, opener=opener,
        sleep=lambda s: None, min_interval_s=0)
    packets = adapter.poll(ctx=None)
    assert len(packets) == 2
    attempted = {urllib.parse.parse_qs(
        urllib.parse.urlparse(r.full_url).query)["aweme_id"][0]
        for r in opener.requests}
    assert attempted == {VID_A, VID_B}
