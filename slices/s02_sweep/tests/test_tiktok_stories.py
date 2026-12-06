"""TikTok stories adapter tests.

Fixture data only — no network, no real story IDs (fake ids
``333...`` / ``444...``), no real handles. The profile page and the
story/item_list API are a fake opener: it records every urllib
Request it receives and answers from canned bytes/dicts shaped like
the real responses (real field names: __UNIVERSAL_DATA_FOR_
REHYDRATION__ / webapp.user-detail / userInfo.user.id /
UserStoryStatus; itemList items with id / createTime / desc /
author.uniqueId / stats.playCount+diggCount+commentCount+shareCount
/ video.duration / story.ExpiredAt / HasMoreAfter / MaxCursor /
status_code). The fixture item is modelled on the live 2026-12-06
@charlidamelio story response (1 video story, empty desc,
ExpiredAt = createTime + 86400s).
"""

import configparser
import json
import os
import urllib.parse

import pytest

from mittified_monitor.core.models import AssetPacket
from sweep import SweepRunner
from tiktok_stories import (
    TikTokStoriesAdapter,
    profile_info,
    stories_from_config,
    storyitem_to_packet,
)
import tiktok_stories as ts_mod

NOW = "2026-12-06T06:00:00+00:00"
AUTHOR_A = "1111111"
AUTHOR_B = "2222222"
STORY_A1 = "3333333333333333333"
STORY_A2 = "3333333333333333334"
STORY_B1 = "4444444444444444444"
HANDLE_A = "creator_alpha"
HANDLE_B = "creator_beta"


def _profile_html(author_id, story_status):
    user = {
        "id": author_id,
        "uniqueId": HANDLE_A if author_id == AUTHOR_A else HANDLE_B,
        "nickname": "Creator",
        "UserStoryStatus": story_status,
        "secUid": "MS4wLjABAAAA-fake-sec-uid-for-fixture-only",
    }
    blob = {
        "__DEFAULT_SCOPE__": {
            "webapp.user-detail": {
                "userInfo": {"user": user},
                "statusCode": 0,
            }
        }
    }
    return (
        '<html><head><script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" '
        f'type="application/json">{json.dumps(blob)}</script></head></html>'
    ).encode("utf-8")


def _story(story_id, author_id, handle, desc="", ts=1796491442,
           expired_ms=None, likes=13100, views=471500, comments=0,
           shares=36, duration=30, photo=False):
    item = {
        "id": story_id,
        "createTime": ts,
        "desc": desc,
        "author": {"id": author_id, "uniqueId": handle,
                   "nickname": "Creator"},
        "stats": {"playCount": views, "diggCount": likes,
                  "commentCount": comments, "shareCount": shares,
                  "collectCount": 0},
        "music": {"title": "original sound"},
        "story": {"ExpiredAt": str(expired_ms) if expired_ms else "",
                  "IsOfficial": False, "Viewed": False},
    }
    if photo:
        item["imagePost"] = {"images": []}
    else:
        item["video"] = {"duration": duration, "ratio": "720p"}
    return item


def _page(items, has_more_after=False, max_cursor="0", status_code=0):
    return {
        "status_code": status_code,
        "status_msg": "",
        "HasMoreAfter": has_more_after,
        "HasMoreBefore": False,
        "MaxCursor": max_cursor,
        "MinCursor": "0",
        "TotalCount": str(len(items)),
        "itemList": items,
    }


class FakeOpener:
    """Fake TikTok web: profile HTML bytes + story API JSON bytes.

    ``profiles`` maps handle -> bytes-or-Exception; ``pages`` maps
    (author_id, cursor) -> dict-or-Exception. Records every Request.
    """

    def __init__(self, profiles=None, pages=None, error=None):
        self.profiles = profiles or {}
        self.pages = pages or {}
        self.error = error
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        if isinstance(self.error, Exception):
            raise self.error
        url = request.full_url
        if "/api/story/item_list/" in url:
            params = urllib.parse.parse_qs(
                urllib.parse.urlparse(url).query)
            author_id = params.get("authorId", [""])[0]
            cursor = int(params.get("cursor", ["0"])[0])
            route = self.pages.get((author_id, cursor))
            if isinstance(route, Exception):
                raise route
            if route is None:
                raise RuntimeError(
                    f"unexpected story api call: {author_id}@{cursor}")
            return json.dumps(route).encode("utf-8")
        handle = url.rsplit("/@", 1)[-1]
        route = self.profiles.get(handle)
        if isinstance(route, Exception):
            raise route
        if route is None:
            raise RuntimeError(
                f"unexpected profile call in fake opener: {handle}")
        return route


@pytest.fixture(autouse=True)
def _reset_host_clock():
    ts_mod._SHARED_HOST_CLOCK.clear()
    yield
    ts_mod._SHARED_HOST_CLOCK.clear()


def _adapter(opener, handles=(HANDLE_A, HANDLE_B)):
    return TikTokStoriesAdapter(
        handles=list(handles), opener=opener, sleep=lambda s: None,
        min_interval_s=0)


# --- profile parsing ------------------------------------------------------

def test_profile_info_parses_author_id_and_flag():
    author_id, status = profile_info(
        _profile_html(AUTHOR_A, 1).decode("utf-8"))
    assert author_id == AUTHOR_A
    assert status == 1
    author_id, status = profile_info(
        _profile_html(AUTHOR_B, 0).decode("utf-8"))
    assert author_id == AUTHOR_B
    assert status == 0


def test_profile_info_unparseable_returns_empty():
    assert profile_info("") == ("", None)
    assert profile_info("<html>no rehydration blob here</html>") == (
        "", None)
    assert profile_info(
        '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" '
        'type="application/json">{not json</script>') == ("", None)
    # Blob present but no user-detail node.
    blob = '{"__DEFAULT_SCOPE__": {}}'
    assert profile_info(
        '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" '
        f'type="application/json">{blob}</script>') == ("", None)


# --- packet mapping -------------------------------------------------------

def test_storyitem_to_packet_maps_real_fields():
    # Modelled on the live 2026-12-06 response: video story, empty
    # desc, ExpiredAt = createTime + 86400s.
    item = _story(STORY_A1, AUTHOR_A, HANDLE_A,
                  expired_ms=1796577842000)
    packet = storyitem_to_packet(item, HANDLE_A, author_id=AUTHOR_A,
                                 now=NOW)
    assert isinstance(packet, AssetPacket)
    assert packet.packet_id == f"tiktok-story-{STORY_A1}"
    assert packet.platform == "tiktok"
    assert packet.kind == "story"
    assert packet.creator_handle == f"@{HANDLE_A}"
    assert packet.source_url == (
        f"https://www.tiktok.com/@{HANDLE_A}/video/{STORY_A1}")
    assert packet.captured_at == NOW
    assert packet.text == ""  # captionless story is still a story
    assert packet.metrics["published"] == "2026-12-05T17:24:02+00:00"
    assert packet.metrics["expires_at"] == "2026-12-06T17:24:02+00:00"
    assert packet.metrics["view_count"] == 471500
    assert packet.metrics["like_count"] == 13100
    assert packet.metrics["comment_count"] == 0
    assert packet.metrics["share_count"] == 36
    assert packet.metrics["duration"] == 30
    assert packet.metrics["is_video"] is True
    assert packet.metrics["music_title"] == "original sound"


def test_storyitem_to_packet_expiry_falls_back_to_plus_24h():
    item = _story(STORY_A1, AUTHOR_A, HANDLE_A, expired_ms=None)
    packet = storyitem_to_packet(item, HANDLE_A, author_id=AUTHOR_A,
                                 now=NOW)
    assert packet.metrics["published"] == "2026-12-05T17:24:02+00:00"
    assert packet.metrics["expires_at"] == "2026-12-06T17:24:02+00:00"


def test_storyitem_to_packet_photo_story_has_no_duration():
    item = _story(STORY_A1, AUTHOR_A, HANDLE_A,
                  expired_ms=1796577842000, photo=True)
    packet = storyitem_to_packet(item, HANDLE_A, author_id=AUTHOR_A,
                                 now=NOW)
    assert packet is not None
    assert packet.metrics["is_video"] is False
    assert "duration" not in packet.metrics


def test_storyitem_to_packet_rejects_unusable_items():
    assert storyitem_to_packet({}, HANDLE_A, author_id=AUTHOR_A,
                               now=NOW) is None
    assert storyitem_to_packet(None, HANDLE_A, author_id=AUTHOR_A,
                               now=NOW) is None
    # Wrong author id: the endpoint is keyed by authorId, so the
    # adapter must drop cross-author items itself.
    assert storyitem_to_packet(
        _story(STORY_A1, AUTHOR_B, HANDLE_B), HANDLE_A,
        author_id=AUTHOR_A, now=NOW) is None
    # Missing id / missing createTime are unusable.
    assert storyitem_to_packet(
        _story("", AUTHOR_A, HANDLE_A), HANDLE_A,
        author_id=AUTHOR_A, now=NOW) is None
    bad_ts = _story(STORY_A1, AUTHOR_A, HANDLE_A, ts="not-a-number")
    assert storyitem_to_packet(bad_ts, HANDLE_A, author_id=AUTHOR_A,
                               now=NOW) is None
    # A captioned story keeps its caption verbatim.
    item = _story(STORY_A1, AUTHOR_A, HANDLE_A, desc="behind the scenes",
                  expired_ms=1796577842000)
    packet = storyitem_to_packet(item, HANDLE_A, author_id=AUTHOR_A,
                                 now=NOW)
    assert packet.text == "behind the scenes"


# --- config ---------------------------------------------------------------

def _cfg(text):
    cfg = configparser.ConfigParser()
    cfg.read_string(text)
    return cfg


def test_stories_from_config_defaults():
    assert stories_from_config(None) is True
    assert stories_from_config(_cfg("[other]\nx = 1\n")) is True
    assert stories_from_config(_cfg("[tiktok]\n")) is True


def test_stories_from_config_parses_values():
    assert stories_from_config(
        _cfg("[tiktok]\nstories_enabled = false\n")) is False
    assert stories_from_config(
        _cfg("[tiktok]\nstories_enabled = yes\n")) is True


# --- adapter --------------------------------------------------------------

def _opener_two_handles(pages_a, pages_b=None):
    profiles = {
        HANDLE_A: _profile_html(AUTHOR_A, 1),
        HANDLE_B: _profile_html(AUTHOR_B, 1),
    }
    pages = {}
    for cursor, page in (pages_a or {}).items():
        pages[(AUTHOR_A, cursor)] = page
    for cursor, page in (pages_b or {}).items():
        pages[(AUTHOR_B, cursor)] = page
    return FakeOpener(profiles=profiles, pages=pages)


def test_poll_collects_stories_per_handle():
    opener = _opener_two_handles(
        {0: _page([_story(STORY_A1, AUTHOR_A, HANDLE_A,
                          expired_ms=1796577842000)])},
        {0: _page([_story(STORY_B1, AUTHOR_B, HANDLE_B,
                          expired_ms=1796577842000)])},
    )
    adapter = _adapter(opener)
    packets = adapter.poll(ctx=None)
    assert [p.packet_id for p in packets] == [
        f"tiktok-story-{STORY_A1}", f"tiktok-story-{STORY_B1}"]
    assert all(p.platform == "tiktok" and p.kind == "story"
               for p in packets)
    assert adapter.skipped_handles == []
    assert adapter.no_story_handles == []


def test_poll_flag_zero_skips_api_call_entirely():
    profiles = {
        HANDLE_A: _profile_html(AUTHOR_A, 0),
        HANDLE_B: _profile_html(AUTHOR_B, 0),
    }
    opener = FakeOpener(profiles=profiles, pages={})
    adapter = _adapter(opener)
    packets = adapter.poll(ctx=None)
    assert packets == []
    assert adapter.skipped_handles == []
    assert adapter.no_story_handles == [HANDLE_A, HANDLE_B]
    assert not any("/api/story/item_list/" in r.full_url
                   for r in opener.requests)
    assert len(opener.requests) == 2  # one profile fetch per handle


def test_poll_flag_missing_still_asks_api():
    profiles = {
        HANDLE_A: _profile_html(AUTHOR_A, 1),
        HANDLE_B: _profile_html(AUTHOR_B, 1),
    }
    # A profile blob with the flag stripped: adapter must not assume
    # "no story" and must call the API.
    user = {"id": AUTHOR_A, "uniqueId": HANDLE_A, "nickname": "Creator"}
    blob = {"__DEFAULT_SCOPE__": {
        "webapp.user-detail": {"userInfo": {"user": user}}}}
    profiles[HANDLE_A] = (
        '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" '
        f'type="application/json">{json.dumps(blob)}</script>'
    ).encode("utf-8")
    opener = FakeOpener(
        profiles=profiles,
        pages={(AUTHOR_A, 0): _page([]),
               (AUTHOR_B, 0): _page(
                   [_story(STORY_B1, AUTHOR_B, HANDLE_B,
                           expired_ms=1796577842000)])},
    )
    adapter = _adapter(opener)
    packets = adapter.poll(ctx=None)
    assert [p.packet_id for p in packets] == [f"tiktok-story-{STORY_B1}"]
    assert adapter.skipped_handles == []


def test_poll_empty_api_answer_is_clean_zero_not_failure():
    opener = _opener_two_handles({0: _page([])}, {0: _page([])})
    adapter = _adapter(opener)
    packets = adapter.poll(ctx=None)
    assert packets == []
    assert adapter.skipped_handles == []


def test_poll_paginates_on_has_more_after():
    opener = _opener_two_handles(
        {0: _page([_story(STORY_A1, AUTHOR_A, HANDLE_A,
                          expired_ms=1796577842000)],
                  has_more_after=True, max_cursor="1796491442839"),
         1796491442839: _page([_story(STORY_A2, AUTHOR_A, HANDLE_A,
                                     expired_ms=1796577842000)])},
        {0: _page([_story(STORY_B1, AUTHOR_B, HANDLE_B,
                          expired_ms=1796577842000)])},
    )
    adapter = _adapter(opener)
    packets = adapter.poll(ctx=None)
    assert [p.packet_id for p in packets] == [
        f"tiktok-story-{STORY_A1}", f"tiktok-story-{STORY_A2}",
        f"tiktok-story-{STORY_B1}"]
    cursors_a = [urllib.parse.parse_qs(
        urllib.parse.urlparse(r.full_url).query)["cursor"][0]
        for r in opener.requests
        if "/api/story/item_list/" in r.full_url
        and f"authorId={AUTHOR_A}" in r.full_url]
    assert cursors_a == ["0", "1796491442839"]


def test_poll_caps_stories_per_handle():
    items = [_story(f"333333333333333333{i}", AUTHOR_A, HANDLE_A,
                    expired_ms=1796577842000) for i in range(5)]
    opener = _opener_two_handles(
        {0: _page(items, has_more_after=True, max_cursor="1796491442839"),
         1796491442839: _page(items)},
        {0: _page([])},
    )
    adapter = TikTokStoriesAdapter(
        handles=[HANDLE_A, HANDLE_B], max_stories_per_handle=2,
        opener=opener, sleep=lambda s: None, min_interval_s=0)
    packets = adapter.poll(ctx=None)
    assert len(packets) == 2  # cap hit on page 1: no page 2 for A


def test_poll_sends_no_auth_headers():
    opener = _opener_two_handles(
        {0: _page([_story(STORY_A1, AUTHOR_A, HANDLE_A,
                          expired_ms=1796577842000)])},
        {0: _page([_story(STORY_B1, AUTHOR_B, HANDLE_B,
                          expired_ms=1796577842000)])},
    )
    adapter = _adapter(opener)
    adapter.poll(ctx=None)
    assert opener.requests, "adapter must call the opener"
    for req in opener.requests:
        headers = {k.lower(): v for k, v in req.header_items()}
        assert "cookie" not in headers
        assert "authorization" not in headers
        assert "msToken" not in req.full_url
        assert "X-Bogus" not in req.full_url
        assert "a_bogus" not in req.full_url
    api_calls = [r for r in opener.requests
                 if "/api/story/item_list/" in r.full_url]
    assert api_calls, "adapter must call the story API"
    for req in api_calls:
        params = urllib.parse.parse_qs(
            urllib.parse.urlparse(req.full_url).query)
        assert params["authorId"] == [AUTHOR_A] or \
            params["authorId"] == [AUTHOR_B]
        assert params["loadBackward"] == ["false"]
        assert params["aid"] == ["1988"]
        assert params["device_platform"] == ["web_pc"]


def test_poll_skips_failed_handle_but_keeps_others():
    opener = _opener_two_handles(
        {0: RuntimeError("HTTP Error 429")},
        {0: _page([_story(STORY_B1, AUTHOR_B, HANDLE_B,
                          expired_ms=1796577842000)])},
    )
    adapter = _adapter(opener)
    packets = adapter.poll(ctx=None)
    assert [p.packet_id for p in packets] == [f"tiktok-story-{STORY_B1}"]
    assert adapter.skipped_handles == [HANDLE_A]
    assert adapter.last_errors and HANDLE_A in adapter.last_errors[0]


def test_poll_nonzero_api_status_is_a_per_handle_failure():
    opener = _opener_two_handles(
        {0: _page([], status_code=10201)},
        {0: _page([_story(STORY_B1, AUTHOR_B, HANDLE_B,
                          expired_ms=1796577842000)])},
    )
    adapter = _adapter(opener)
    packets = adapter.poll(ctx=None)
    assert len(packets) == 1
    assert adapter.skipped_handles == [HANDLE_A]


def test_poll_unparseable_profile_is_a_per_handle_failure():
    profiles = {
        HANDLE_A: b"<html>no rehydration blob here</html>",
        HANDLE_B: _profile_html(AUTHOR_B, 1),
    }
    opener = FakeOpener(
        profiles=profiles,
        pages={(AUTHOR_B, 0): _page(
            [_story(STORY_B1, AUTHOR_B, HANDLE_B,
                    expired_ms=1796577842000)])},
    )
    adapter = _adapter(opener)
    packets = adapter.poll(ctx=None)
    assert [p.packet_id for p in packets] == [f"tiktok-story-{STORY_B1}"]
    assert adapter.skipped_handles == [HANDLE_A]


def test_poll_all_handles_failed_raises():
    opener = FakeOpener({}, error=RuntimeError("HTTP Error 503"))
    adapter = _adapter(opener)
    with pytest.raises(RuntimeError, match="all handles failed"):
        adapter.poll(ctx=None)


def test_poll_all_handles_no_story_does_not_raise():
    profiles = {
        HANDLE_A: _profile_html(AUTHOR_A, 0),
        HANDLE_B: _profile_html(AUTHOR_B, 0),
    }
    opener = FakeOpener(profiles=profiles, pages={})
    adapter = _adapter(opener)
    assert adapter.poll(ctx=None) == []  # clean zero, not a failure


def test_poll_enforces_pacing_between_calls():
    sleeps = []
    opener = _opener_two_handles(
        {0: _page([_story(STORY_A1, AUTHOR_A, HANDLE_A,
                          expired_ms=1796577842000)])},
        {0: _page([_story(STORY_B1, AUTHOR_B, HANDLE_B,
                          expired_ms=1796577842000)])},
    )
    adapter = TikTokStoriesAdapter(
        handles=[HANDLE_A, HANDLE_B], opener=opener,
        sleep=sleeps.append, min_interval_s=2.0)
    adapter.poll(ctx=None)
    assert sleeps, "adapter must sleep between tiktok.com requests"
    assert all(s > 0 for s in sleeps)


def test_poll_uses_ctx_now_for_capture_time():
    opener = _opener_two_handles(
        {0: _page([_story(STORY_A1, AUTHOR_A, HANDLE_A,
                          expired_ms=1796577842000)])},
        {0: _page([])},
    )

    class Ctx:
        now = NOW

    adapter = _adapter(opener)
    packets = adapter.poll(ctx=Ctx())
    assert packets and packets[0].captured_at == NOW


# --- runner integration ---------------------------------------------------

def _read_jsonl(base, name):
    path = os.path.join(base, f"{name}.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_runner_stores_story_packets(tmp_path):
    opener = _opener_two_handles(
        {0: _page([_story(STORY_A1, AUTHOR_A, HANDLE_A,
                          expired_ms=1796577842000)])},
        {0: _page([_story(STORY_B1, AUTHOR_B, HANDLE_B,
                          expired_ms=1796577842000)])},
    )
    adapter = _adapter(opener)
    report = SweepRunner(base=str(tmp_path)).run([adapter], now=NOW)
    assert report.total_packets == 2
    assert report.failed_surfaces == []
    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 2
    assert {p["platform"] for p in stored} == {"tiktok"}
    assert {p["kind"] for p in stored} == {"story"}
    assert all(p["source_url"].startswith("https://www.tiktok.com/")
               for p in stored)
    assert all(p["creator_handle"] and p["captured_at"] for p in stored)
    assert all(p["metrics"]["expires_at"] for p in stored)
    # Repeat pass dedupes on packet_id (task 18).
    report2 = SweepRunner(base=str(tmp_path)).run([adapter], now=NOW)
    assert report2.total_packets == 0
    assert report2.duplicates == 2
