"""fetch_stories CLI tests — fixture/fake data only, no network.

The live path (session chain + downloads) is proven by running the
CLI against the real session file; these tests prove the CODE paths
with fakes: media-URL picking (mobile + legacy shapes), userid
resolution order (cache -> instagrapi -> loader), per-item
downloading (filenames, sizes, skips), the zero-stories result,
and the no-session exit code. No real handles, no real media, no
network calls.
"""

import json
import os
from datetime import datetime, timezone

import pytest

from fetch_stories import (
    build_parser,
    download_item,
    fetch_handle,
    format_bytes,
    main,
    resolve_userid,
)
from stories import (
    _MobileStoryItem,
    _best_media_url,
    legacy_reels_to_stories,
)


# --- fakes -------------------------------------------------------------

class FakeStoryItem:
    """Story item with a media URL (what _MobileStoryItem carries)."""

    def __init__(self, mediaid="333111222444555", is_video=False,
                 media_url="https://cdn.example.com/story.jpg",
                 date_utc=None, expiring_utc=None):
        self.mediaid = mediaid
        self.is_video = is_video
        self.media_url = media_url
        self.date_utc = date_utc or datetime(2026, 12, 6, 5, 0, 0,
                                             tzinfo=timezone.utc)
        self.expiring_utc = expiring_utc
        self.caption = ""


class FakeStory:
    def __init__(self, items):
        self._items = list(items)

    def get_items(self):
        yield from self._items


class FakeProfile:
    def __init__(self, userid="5737441889", is_private=False):
        self.userid = userid
        self.is_private = is_private


class FakeLoader:
    """Loader fake: profile + get_stories + _remember_userid."""

    def __init__(self, stories_by_userid=None, cache_path=None):
        self.stories_by_userid = stories_by_userid or {}
        self.cache_path = cache_path
        self.profile_calls = []
        self.remembered = []

    def profile(self, handle):
        self.profile_calls.append(handle)
        return FakeProfile()

    def get_stories(self, userids):
        return self.stories_by_userid.get(str(userids[0]), [])

    def _remember_userid(self, handle, userid, is_private=False):
        from stories import _load_userid_cache, _save_userid_cache

        self.remembered.append((handle, userid))
        cache = _load_userid_cache(self.cache_path)
        cache[handle.lower()] = {
            "userid": str(userid), "is_private": bool(is_private),
            "resolved_at": "2026-12-08T00:00:00+00:00",
        }
        _save_userid_cache(self.cache_path, cache)


class FakeSessionState:
    """SessionState-shaped: only .path is read by the cache helpers."""

    def __init__(self, path, cookies=()):
        self.path = str(path)
        self.cookies = list(cookies)


class FakeInstagrapiInfo:
    def __init__(self, username):
        self.username = username


class FakeInstagrapiClient:
    def __init__(self, mapping):
        self.mapping = mapping  # handle -> (uid, confirmed username)
        self.calls = []

    def user_id_from_username(self, handle):
        self.calls.append(("id", handle))
        return self.mapping[handle][0]

    def user_info(self, uid):
        self.calls.append(("info", uid))
        for handle, (known_uid, username) in self.mapping.items():
            if known_uid == uid:
                return FakeInstagrapiInfo(username)
        raise ValueError("unknown uid")


class FakeResponse:
    """requests-Response-shaped: status, headers, iter_content, ctx."""

    def __init__(self, body=b"fake-media-bytes", status=200,
                 content_type="image/jpeg"):
        self._body = body
        self.status_code = status
        self.headers = {"Content-Type": content_type}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_content(self, chunk_size):
        yield self._body


# --- media URL picking -------------------------------------------------

def test_best_media_url_picks_widest_image_candidate():
    raw = {"media_type": 1, "image_versions2": {"candidates": [
        {"url": "https://cdn.example.com/small.jpg", "width": 320,
         "height": 568},
        {"url": "https://cdn.example.com/big.jpg", "width": 1080,
         "height": 1920},
    ]}}
    assert _best_media_url(raw) == "https://cdn.example.com/big.jpg"


def test_best_media_url_picks_widest_video_version():
    raw = {"media_type": 2, "video_versions": [
        {"url": "https://cdn.example.com/low.mp4", "width": 480,
         "height": 854, "type": 101},
        {"url": "https://cdn.example.com/high.mp4", "width": 720,
         "height": 1280, "type": 101},
    ], "image_versions2": {"candidates": [
        {"url": "https://cdn.example.com/poster.jpg", "width": 1080,
         "height": 1920},
    ]}}
    assert _best_media_url(raw) == "https://cdn.example.com/high.mp4"


def test_best_media_url_video_without_versions_is_empty():
    # A video item with no video_versions is undownloadable — the
    # poster image is NOT a substitute for the video.
    raw = {"media_type": 2, "image_versions2": {"candidates": [
        {"url": "https://cdn.example.com/poster.jpg", "width": 1080,
         "height": 1920},
    ]}}
    assert _best_media_url(raw) == ""


def test_best_media_url_precomputed_wins():
    raw = {"media_type": 1,
           "media_url": "https://cdn.example.com/precomputed.jpg",
           "image_versions2": {"candidates": [
               {"url": "https://cdn.example.com/other.jpg",
                "width": 1080, "height": 1920},
           ]}}
    assert _best_media_url(raw) == \
        "https://cdn.example.com/precomputed.jpg"


def test_mobile_story_item_carries_media_url():
    item = _MobileStoryItem({
        "id": "333111222444555_5737441889", "taken_at": 1765000000,
        "expiring_at": 1765086400, "media_type": 1,
        "image_versions2": {"candidates": [
            {"url": "https://cdn.example.com/s.jpg", "width": 320,
             "height": 568},
            {"url": "https://cdn.example.com/b.jpg", "width": 1080,
             "height": 1920},
        ]},
    })
    assert item.mediaid == "333111222444555"
    assert item.is_video is False
    assert item.media_url == "https://cdn.example.com/b.jpg"


def test_legacy_story_item_carries_media_url():
    data = {"data": {"reels_media": [{
        "items": [{
            "id": "444555666777888_5737441889",
            "taken_at_timestamp": 1765000000,
            "expiring_at_timestamp": 1765086400,
            "is_video": True,
            "video_resources": [
                {"src": "https://cdn.example.com/l.mp4",
                 "config_width": 480, "config_height": 854},
                {"src": "https://cdn.example.com/h.mp4",
                 "config_width": 720, "config_height": 1280},
            ],
        }],
    }]}}
    stories = legacy_reels_to_stories(data)
    assert len(stories) == 1
    items = list(stories[0].get_items())
    assert len(items) == 1
    assert items[0].is_video is True
    assert items[0].media_url == "https://cdn.example.com/h.mp4"


# --- userid resolution -------------------------------------------------

def test_resolve_userid_cache_hit_never_touches_instagrapi(tmp_path):
    cache_path = tmp_path / "instagram_userids.json"
    cache_path.write_text(json.dumps({
        "duckybhai": {"userid": "5737441889", "is_private": False,
                      "resolved_at": "2026-12-07T00:57:28+00:00"},
    }), encoding="utf-8")
    state = FakeSessionState(tmp_path / "storage_state.json")
    loader = FakeLoader(cache_path=str(cache_path))

    def _no_client(_state):
        raise AssertionError("instagrapi must not be built on a hit")

    userid, is_private, source = resolve_userid(
        loader, state, "duckybhai", client_factory=_no_client)
    assert (userid, is_private, source) == (
        "5737441889", False, "cache")
    assert loader.profile_calls == []


def test_resolve_userid_instagrapi_on_miss_and_remembers(tmp_path):
    state = FakeSessionState(tmp_path / "storage_state.json")
    loader = FakeLoader(cache_path=str(tmp_path / "instagram_userids.json"))
    client = FakeInstagrapiClient(
        {"newhandle": ("999888777", "newhandle")})
    userid, is_private, source = resolve_userid(
        loader, state, "newhandle",
        client_factory=lambda _s: client)
    assert (userid, is_private, source) == ("999888777", False,
                                            "instagrapi")
    assert loader.remembered == [("newhandle", "999888777")]
    assert loader.profile_calls == []
    saved = json.loads((tmp_path / "instagram_userids.json")
                       .read_text(encoding="utf-8"))
    assert saved["newhandle"]["userid"] == "999888777"


def test_resolve_userid_instagrapi_mismatch_falls_to_loader(tmp_path):
    state = FakeSessionState(tmp_path / "storage_state.json")
    loader = FakeLoader(cache_path=str(tmp_path / "instagram_userids.json"))
    client = FakeInstagrapiClient(
        {"otherhandle": ("111222333", "somebodyelse")})
    userid, is_private, source = resolve_userid(
        loader, state, "otherhandle",
        client_factory=lambda _s: client)
    # Mismatch: the confirmed username is not the handle asked for,
    # so the instagrapi answer is refused and the loader resolves.
    assert (userid, is_private, source) == (
        "5737441889", False, "loader")
    assert loader.profile_calls == ["otherhandle"]
    assert loader.remembered == []


# --- downloading -------------------------------------------------------

def test_download_item_writes_file_with_size_and_ext(tmp_path):
    item = FakeStoryItem(mediaid="333111222444555", is_video=False)
    dest = tmp_path / "out"
    dest.mkdir()
    calls = []

    def _get(url, timeout=30):
        calls.append(url)
        return FakeResponse(body=b"0123456789", content_type="image/jpeg")

    filename, size = download_item(item, dest, http_get=_get)
    assert filename == "20261206T050000Z_333111222444555.jpg"
    assert size == 10
    assert (dest / filename).read_bytes() == b"0123456789"
    assert calls == ["https://cdn.example.com/story.jpg"]


def test_download_item_video_ext_from_content_type(tmp_path):
    item = FakeStoryItem(mediaid="444555666777888", is_video=True,
                         media_url="https://cdn.example.com/noext?x=1")
    dest = tmp_path / "out"
    dest.mkdir()

    def _get(url, timeout=30):
        return FakeResponse(body=b"vid", content_type="video/mp4")

    filename, size = download_item(item, dest, http_get=_get)
    assert filename == "20261206T050000Z_444555666777888.mp4"
    assert size == 3


def test_download_item_without_url_is_skipped(tmp_path):
    item = FakeStoryItem(media_url="")
    dest = tmp_path / "out"
    dest.mkdir()
    assert download_item(item, dest, http_get=lambda u, timeout=30:
                         (_ for _ in ()).throw(AssertionError("no fetch"))) \
        is None
    assert list(dest.iterdir()) == []


def test_download_item_http_error_raises(tmp_path):
    item = FakeStoryItem()
    dest = tmp_path / "out"
    dest.mkdir()

    def _get(url, timeout=30):
        return FakeResponse(body=b"", status=404,
                            content_type="text/html")

    with pytest.raises(RuntimeError, match="HTTP 404"):
        download_item(item, dest, http_get=_get)


# --- fetch_handle ------------------------------------------------------

def _fake_loader_with(cache_path, stories):
    return FakeLoader(stories_by_userid={"5737441889": stories},
                      cache_path=str(cache_path))


def test_fetch_handle_downloads_and_writes_manifest(tmp_path):
    cache_path = tmp_path / "instagram_userids.json"
    cache_path.write_text(json.dumps({
        "duckybhai": {"userid": "5737441889", "is_private": False,
                      "resolved_at": "2026-12-07T00:57:28+00:00"},
    }), encoding="utf-8")
    state = FakeSessionState(tmp_path / "storage_state.json")
    loader = _fake_loader_with(cache_path, [FakeStory([
        FakeStoryItem(mediaid="111", is_video=True,
                      media_url="https://cdn.example.com/a.mp4"),
        FakeStoryItem(mediaid="222", is_video=False,
                      media_url="https://cdn.example.com/b.jpg"),
        FakeStoryItem(mediaid="333", is_video=False, media_url=""),
    ])])
    out = tmp_path / "stories"

    def _get(url, timeout=30):
        ctype = ("video/mp4" if url.endswith(".mp4")
                 else "image/jpeg")
        return FakeResponse(body=b"x" * 7, content_type=ctype)

    summary = fetch_handle(loader, state, "duckybhai", str(out),
                           http_get=_get, date_str="2026-12-08")
    assert summary["stories"] == 3
    assert (summary["images"], summary["videos"]) == (2, 1)
    assert summary["source"] == "cache"
    assert len(summary["downloaded"]) == 2
    assert len(summary["skipped"]) == 1
    assert summary["skipped"][0]["media_id"] == "333"
    assert summary["total_bytes"] == 14
    dest = out / "2026-12-08" / "duckybhai"
    assert (dest / "manifest.json").exists()
    manifest = json.loads((dest / "manifest.json").read_text(
        encoding="utf-8"))
    assert manifest["handle"] == "duckybhai"
    assert [d["filename"] for d in manifest["downloaded"]] == [
        "20261206T050000Z_111.mp4", "20261206T050000Z_222.jpg"]


def test_fetch_handle_zero_stories_is_a_result_not_an_error(tmp_path):
    cache_path = tmp_path / "instagram_userids.json"
    cache_path.write_text(json.dumps({
        "duckybhai": {"userid": "5737441889", "is_private": False,
                      "resolved_at": "2026-12-07T00:57:28+00:00"},
    }), encoding="utf-8")
    state = FakeSessionState(tmp_path / "storage_state.json")
    loader = _fake_loader_with(cache_path, [])
    out = tmp_path / "stories"
    summary = fetch_handle(loader, state, "duckybhai", str(out),
                           http_get=lambda u, timeout=30: None,
                           date_str="2026-12-08")
    assert summary["stories"] == 0
    assert summary["downloaded"] == []
    assert summary["error"] == ""
    assert not (out / "2026-12-08" / "duckybhai").exists()


def test_fetch_handle_private_profile_skips(tmp_path):
    state = FakeSessionState(tmp_path / "storage_state.json")

    class PrivateLoader(FakeLoader):
        def profile(self, handle):
            return FakeProfile(is_private=True)

    loader = PrivateLoader(
        cache_path=str(tmp_path / "instagram_userids.json"))
    summary = fetch_handle(loader, state, "someone", str(tmp_path),
                           http_get=lambda u, timeout=30: None,
                           date_str="2026-12-08")
    assert summary["error"].startswith("private profile")
    assert summary["stories"] == 0


# --- CLI surface -------------------------------------------------------

def test_format_bytes():
    assert format_bytes(0) == "0 B"
    assert format_bytes(123) == "123 B"
    assert format_bytes(1234) == "1.2 KB"
    assert format_bytes(1234567) == "1.2 MB"


def test_parser_requires_usernames_and_defaults_out():
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([])
    args = parser.parse_args(["duckybhai"])
    assert args.usernames == ["duckybhai"]
    assert args.out is None
    assert args.session is None


def test_main_no_session_file_returns_2(tmp_path, capsys):
    rc = main(["duckybhai", "--data-dir", str(tmp_path)])
    assert rc == 2
    assert "no session file" in capsys.readouterr().err
