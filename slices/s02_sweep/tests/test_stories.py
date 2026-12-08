"""Stories adapter tests — fixture/fake data only, no network.

The live verdict (2026-12-06, re-probed same day) is that story
CONTENT on both surfaces is login-blocked, so these tests prove the
CODE paths with fakes: the Instagram mapping (so a future unblock
works), the login-required circuit breaker, and the Facebook bucket
parsing — including the corrected 2026-12-06 finding that a
non-null ``first_story_to_show`` means a LIVE story whose content
is gated (recorded, never packetized), while an empty bucket means
no live story right now (not a block). No real handles, no real
bucket ids, no instaloader NETWORK calls (one test constructs a
real Instaloader only to prove the session apply sets its
``context.username`` — construction + cookie-jar set, no request).
"""

from datetime import datetime, timezone
import json

import pytest

from facebook import FacebookBlockedError
from instaloader import (ConnectionException, LoginRequiredException,
                         TooManyRequestsException)
from instagram import InstaloaderLoader
# SessionFileError comes from `stories` (not `sessions`): the slice is
# importable two ways (bare `sessions` vs package `s02_sweep.sessions`)
# and the two copies are different class objects — the one `stories`
# raises is the one it bound, so tests must catch that exact object.
from sessions import SessionHaltError, load_session_state
from stories import SessionFileError
from stories import (
    FACEBOOK_BLOCKED_REASON,
    FacebookStoriesAdapter,
    InstagramStoriesAdapter,
    _RealStoriesLoader,
    _decode_story_id,
    _load_userid_cache,
    _profile_id_from_page,
    _save_userid_cache,
    build_facebook_stories_adapters,
    build_instagram_stories_adapters,
    extract_facebook_story_bucket,
    facebook_storyitem_to_packet,
    legacy_reels_to_stories,
    mobile_reels_to_stories,
    polaris_reels_to_stories,
    storyitem_to_packet,
)

NOW = "2026-12-06T07:00:00+00:00"


# --- fakes -------------------------------------------------------------

class FakeStoryItem:
    def __init__(self, mediaid="333111222444555", caption="hello story",
                 date_utc=None, expiring_utc=None, is_video=False,
                 shortcode="C0xStory"):
        self.mediaid = mediaid
        self.caption = caption
        self.date_utc = date_utc or datetime(2026, 12, 6, 5, 0, 0,
                                             tzinfo=timezone.utc)
        self.expiring_utc = expiring_utc
        self.is_video = is_video
        self.shortcode = shortcode


class FakeStory:
    def __init__(self, items):
        self._items = items

    def get_items(self):
        yield from self._items


class FakeProfile:
    def __init__(self, userid=12345, is_private=False):
        self.userid = userid
        self.is_private = is_private


def _exc(name, message=""):
    return type(name, (Exception,), {})(message or name)


class FakeStoriesLoader:
    """handle -> FakeProfile; userids -> list[FakeStory] | Exception."""

    def __init__(self, profiles, stories):
        self._profiles = profiles
        self._stories = stories

    def profile(self, handle):
        value = self._profiles[handle]
        if isinstance(value, Exception):
            raise value
        return value

    def get_stories(self, userids):
        value = self._stories
        if isinstance(value, Exception):
            raise value
        return value


# Fixture HTML in the exact live shape (fake bucket id): a story_bucket
# node whose first_story_to_show is null — no live story on that page
# right now (NOT a block: the 2026-12-06 re-probe proved the node
# populates when a story is live, e.g. cnn/natgeo).
FB_EMPTY_BUCKET_HTML = (
    '<html><body>'
    '"story_bucket":{"nodes":[{"should_show_close_friend_badge":false,'
    '"id":"111222333444555","first_story_to_show":null}]},'
    '"is_additional_profile_plus":true'
    '</body></html>'
)

# Fixture HTML in the live-story shape (fake ids; story id is base64
# "S:_ISC:1234567890123456", the real encoding): first_story_to_show
# is non-null but carries no media/timestamp/text — a live story
# whose content is login-gated.
FB_LIVE_BUCKET_HTML = (
    '<html><body>'
    '"story_bucket":{"nodes":[{"should_show_close_friend_badge":false,'
    '"id":"111222333444555","first_story_to_show":'
    '{"id":"UzpfSVNDOjEyMzQ1Njc4OTAxMjM0NTY=",'
    '"story_card_seen_state":{"is_seen_by_viewer":false},'
    '"story_overlays":[{"__typename":"StoryOverlayLinkSticker"}]}}]},'
    '"is_additional_profile_plus":true'
    '</body></html>'
)

FB_WITH_ITEM_HTML = (
    '<html><body>'
    '"story_bucket":{"nodes":[{"should_show_close_friend_badge":false,'
    '"id":"111222333444555","first_story_to_show":{"id":"777888999"},'
    '"items":[{"id":"777888999","text":"story text here",'
    '"creation_time":1796300000}]}]},'
    '"is_additional_profile_plus":true'
    '</body></html>'
)


class FakeCtx:
    now = NOW


# --- instagram mapping -------------------------------------------------

def test_storyitem_to_packet_maps_story_fields():
    item = FakeStoryItem(
        expiring_utc=datetime(2026, 12, 7, 5, 0, 0, tzinfo=timezone.utc))
    packet = storyitem_to_packet(item, "mittified", now=NOW)
    assert packet is not None
    assert packet.platform == "instagram"
    assert packet.kind == "story"
    assert packet.creator_handle == "@mittified"
    assert packet.source_url == (
        "https://www.instagram.com/stories/mittified/333111222444555/")
    assert packet.text == "hello story"
    assert packet.metrics["published"] == "2026-12-06T05:00:00+00:00"
    assert packet.metrics["expires_at"] == "2026-12-07T05:00:00+00:00"
    assert packet.metrics["is_video"] is False


def test_storyitem_expiry_defaults_to_published_plus_24h():
    packet = storyitem_to_packet(FakeStoryItem(), "duckybhai", now=NOW)
    assert packet.metrics["published"] == "2026-12-06T05:00:00+00:00"
    assert packet.metrics["expires_at"] == "2026-12-07T05:00:00+00:00"


def test_storyitem_without_mediaid_is_unusable():
    assert storyitem_to_packet(FakeStoryItem(mediaid=""), "x") is None


def test_instagram_adapter_polls_fake_stories():
    loader = FakeStoriesLoader(
        {"mittified": FakeProfile(userid=1)},
        [FakeStory([FakeStoryItem(), FakeStoryItem("999888777666555")])])
    adapter = InstagramStoriesAdapter(["mittified"], loader=loader,
                                      sleep=lambda s: None)
    packets = adapter.poll(FakeCtx())
    assert len(packets) == 2
    assert all(p.kind == "story" for p in packets)
    assert len({p.packet_id for p in packets}) == 2  # dedupe-safe ids
    assert adapter.circuit_open is False


def test_instagram_adapter_skips_private_profiles():
    loader = FakeStoriesLoader(
        {"someone": FakeProfile(userid=1, is_private=True)}, [])
    adapter = InstagramStoriesAdapter(["someone"], loader=loader,
                                      sleep=lambda s: None)
    assert adapter.poll(FakeCtx()) == []
    assert adapter.skipped_private == ["someone"]
    assert adapter.circuit_open is False


def test_instagram_adapter_login_required_trips_breaker_and_latches():
    loader = FakeStoriesLoader(
        {"mittified": FakeProfile(userid=1)},
        _exc("LoginRequiredException", "Login required."))
    adapter = InstagramStoriesAdapter(["mittified"], loader=loader,
                                      sleep=lambda s: None)
    assert adapter.poll(FakeCtx()) == []
    assert adapter.circuit_open is True
    assert "Login" in adapter.blocked_reason
    # Second poll stays a no-op — never retries into the flag.
    assert adapter.poll(FakeCtx()) == []
    assert adapter.circuit_open is True


def test_instagram_adapter_empty_stories_is_not_a_block():
    loader = FakeStoriesLoader({"mittified": FakeProfile(userid=1)}, [])
    adapter = InstagramStoriesAdapter(["mittified"], loader=loader,
                                      sleep=lambda s: None)
    assert adapter.poll(FakeCtx()) == []
    assert adapter.circuit_open is False
    assert adapter.blocked_reason == ""


# --- facebook bucket parsing -------------------------------------------

def test_extract_empty_bucket_is_present_but_itemless():
    bucket = extract_facebook_story_bucket(FB_EMPTY_BUCKET_HTML)
    assert bucket is not None
    assert bucket["bucket_id"] == "111222333444555"
    assert bucket["first_story_to_show"] is None
    assert bucket["items"] == []


def test_extract_no_bucket_returns_none():
    assert extract_facebook_story_bucket("<html>no stories here</html>") \
        is None


def test_facebook_storyitem_maps_with_24h_expiry():
    packet = facebook_storyitem_to_packet(
        {"id": "777888999", "text": "story text here",
         "creation_time": 1796300000, "bucket_id": "111222333444555"},
        "duckybhaivlogs", now=NOW)
    assert packet is not None
    assert packet.platform == "facebook"
    assert packet.kind == "story"
    assert packet.text == "story text here"
    assert packet.metrics["published"] == "2026-12-03T12:13:20+00:00"
    assert packet.metrics["expires_at"] == "2026-12-04T12:13:20+00:00"


def test_extract_live_bucket_carries_first_story_only():
    bucket = extract_facebook_story_bucket(FB_LIVE_BUCKET_HTML)
    assert bucket is not None
    assert bucket["bucket_id"] == "111222333444555"
    first = bucket["first_story_to_show"]
    assert first["id"] == "UzpfSVNDOjEyMzQ1Njc4OTAxMjM0NTY="
    assert first["story_card_seen_state"] == {"is_seen_by_viewer": False}
    assert bucket["items"] == []  # no media/timestamp/text travels


def test_decode_story_id_unwraps_s_isc_base64():
    assert _decode_story_id("UzpfSVNDOjEyMzQ1Njc4OTAxMjM0NTY=") \
        == "1234567890123456"
    assert _decode_story_id("UzpfSVNDOjE0OTE3ODI2NzkxNzM5MTQ=") \
        == "1491782679173914"
    assert _decode_story_id("not-base64!!") == "not-base64!!"
    assert _decode_story_id("") == ""


def test_facebook_adapter_empty_bucket_is_not_a_block():
    # Corrected 2026-12-06: an empty bucket means no live story
    # right now — the node populates when a story is live (cnn /
    # natgeo), so all-empty is not a login block.
    adapter = FacebookStoriesAdapter(
        ["duckybhaivlogs", "ThePakistanConnect"],
        opener=lambda url: FB_EMPTY_BUCKET_HTML, sleep=lambda s: None,
        min_interval_s=0)
    assert adapter.poll(FakeCtx()) == []
    assert adapter.empty_buckets == ["duckybhaivlogs", "ThePakistanConnect"]
    assert adapter.live_buckets == []
    assert adapter.blocked_reason == ""


def test_facebook_adapter_live_bucket_records_gated_story():
    adapter = FacebookStoriesAdapter(
        ["cnn"],
        opener=lambda url: FB_LIVE_BUCKET_HTML, sleep=lambda s: None,
        min_interval_s=0)
    assert adapter.poll(FakeCtx()) == []  # no content -> no packet
    assert adapter.live_buckets == [{
        "page": "cnn",
        "bucket_id": "111222333444555",
        "story_id": "1234567890123456",
        "story_id_raw": "UzpfSVNDOjEyMzQ1Njc4OTAxMjM0NTY=",
        "overlays": [{"__typename": "StoryOverlayLinkSticker"}],
    }]
    assert adapter.blocked_reason == FACEBOOK_BLOCKED_REASON


def test_facebook_adapter_mixed_pages_empty_and_live():
    def opener(url):
        return FB_LIVE_BUCKET_HTML if "cnn" in url \
            else FB_EMPTY_BUCKET_HTML

    adapter = FacebookStoriesAdapter(
        ["cnn", "duckybhaivlogs"], opener=opener,
        sleep=lambda s: None, min_interval_s=0)
    assert adapter.poll(FakeCtx()) == []
    assert adapter.empty_buckets == ["duckybhaivlogs"]
    assert [b["page"] for b in adapter.live_buckets] == ["cnn"]
    assert adapter.blocked_reason == FACEBOOK_BLOCKED_REASON


def test_facebook_adapter_maps_items_when_bucket_carries_them():
    adapter = FacebookStoriesAdapter(
        ["duckybhaivlogs"],
        opener=lambda url: FB_WITH_ITEM_HTML, sleep=lambda s: None,
        min_interval_s=0)
    packets = adapter.poll(FakeCtx())
    assert len(packets) == 1
    assert packets[0].kind == "story"
    assert packets[0].text == "story text here"
    assert adapter.blocked_reason == ""


def test_facebook_adapter_page_without_bucket_is_a_soft_failure():
    adapter = FacebookStoriesAdapter(
        ["duckybhaivlogs"],
        opener=lambda url: "<html>layout changed</html>",
        sleep=lambda s: None, min_interval_s=0)
    assert adapter.poll(FakeCtx()) == []
    assert adapter.blocked_reason == ""
    assert len(adapter.last_errors) == 1


# --- builders ------------------------------------------------------------

class FakeConfig:
    def __init__(self, mapping):
        self._mapping = mapping

    def get(self, section, key, fallback=""):
        return self._mapping.get((section, key), fallback)


def test_build_instagram_stories_adapters_reads_mirrors_key():
    adapters = build_instagram_stories_adapters(
        FakeConfig({("mirrors", "instagram"): "mittified, duckybhai"}))
    assert len(adapters) == 1
    assert adapters[0].handles == ["mittified", "duckybhai"]


def test_build_instagram_stories_adapters_empty_config_builds_none():
    assert build_instagram_stories_adapters(FakeConfig({})) == []


def test_build_facebook_stories_adapters_reads_pages_key():
    adapters = build_facebook_stories_adapters(
        FakeConfig({("facebook", "pages"): "duckybhaivlogs"}))
    assert len(adapters) == 1
    assert adapters[0].pages == ["duckybhaivlogs"]


# --- logged-in session plumbing (Bushra's pick, 2026-12-06) -----------

def _write_session_state(tmp_path, username=None, extra_cookies=None):
    """Fake storage_state.json (fake cookie values only)."""
    path = tmp_path / "storage_state.json"
    data = {
        "cookies": [
            {"name": "sessionid", "value": "fixture-sessionid",
             "domain": ".instagram.com", "path": "/",
             "expires": -1, "secure": True, "httpOnly": True},
        ],
        "origins": [],
    }
    for cookie in (extra_cookies or []):
        data["cookies"].append(dict(cookie))
    if username is not None:
        data["username"] = username
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


_FB_COOKIE = {"name": "c_user", "value": "fixture-fb-user",
              "domain": ".facebook.com", "path": "/",
              "expires": -1, "secure": True, "httpOnly": True}


class CountingFakeStoriesLoader(FakeStoriesLoader):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.profile_calls = 0
        self.get_stories_calls = 0

    def profile(self, handle):
        self.profile_calls += 1
        return super().profile(handle)

    def get_stories(self, userids):
        self.get_stories_calls += 1
        return super().get_stories(userids)


class RecordingApplier:
    """Test seam: records session application, applies nothing real."""

    def __init__(self):
        self.calls: list = []

    def __call__(self, loader, session_state):
        self.calls.append((loader, session_state))
        return 1


class FakeFetchBrowser:
    """SessionBrowser stand-in: fetch(url) via a handler."""

    def __init__(self, handler):
        self._handler = handler
        self.calls: list[str] = []

    def fetch(self, url):
        self.calls.append(url)
        return self._handler(url)


def _ig_loader_with_stories():
    return CountingFakeStoriesLoader(
        {"mittified": FakeProfile(userid=1)},
        [FakeStory([FakeStoryItem()])])


def test_instagram_session_applied_once_and_packets_flow(tmp_path):
    state = load_session_state(_write_session_state(tmp_path))
    applier = RecordingApplier()
    adapter = InstagramStoriesAdapter(
        ["mittified"], loader=_ig_loader_with_stories(),
        sleep=lambda s: None, session_state=state,
        session_applier=applier)
    assert adapter.session_mode == "session"
    packets = adapter.poll(FakeCtx())
    assert len(packets) == 1 and packets[0].kind == "story"
    assert len(applier.calls) == 1
    assert applier.calls[0][1] is state
    assert adapter.circuit_open is False
    # Second poll does not re-apply the session (the fake loader
    # replays the same story, so packets flow again — the point is
    # the applier ran exactly once).
    assert len(adapter.poll(FakeCtx())) == 1
    assert len(applier.calls) == 1


def test_instagram_session_accepts_a_path_string(tmp_path):
    adapter = InstagramStoriesAdapter(
        ["mittified"], loader=_ig_loader_with_stories(),
        sleep=lambda s: None,
        session_state=_write_session_state(tmp_path),
        session_applier=RecordingApplier())
    assert adapter.session_mode == "session"
    assert len(adapter.poll(FakeCtx())) == 1


def test_instagram_anonymous_never_applies_a_session():
    applier = RecordingApplier()
    adapter = InstagramStoriesAdapter(
        ["mittified"], loader=_ig_loader_with_stories(),
        sleep=lambda s: None, session_applier=applier)
    assert adapter.session_mode == "anonymous"
    assert len(adapter.poll(FakeCtx())) == 1
    assert applier.calls == []


def test_instagram_session_captcha_halts_and_latches(tmp_path):
    state = load_session_state(_write_session_state(tmp_path))
    loader = CountingFakeStoriesLoader(
        {"mittified": FakeProfile(userid=1)},
        _exc("TooManyRequestsException",
             "captcha challenge required"))
    adapter = InstagramStoriesAdapter(
        ["mittified"], loader=loader, sleep=lambda s: None,
        session_state=state, session_applier=RecordingApplier())
    assert adapter.poll(FakeCtx()) == []
    assert adapter.circuit_open is True
    assert adapter.halted is True
    assert "captcha" in adapter.halt_reason.lower()
    # Latched: the second poll never touches the loader again.
    assert adapter.poll(FakeCtx()) == []
    assert loader.get_stories_calls == 1


def test_instagram_session_429_message_halts(tmp_path):
    state = load_session_state(_write_session_state(tmp_path))
    loader = CountingFakeStoriesLoader(
        {"mittified": FakeProfile(userid=1)},
        Exception("HTTP 429 Too Many Requests"))
    adapter = InstagramStoriesAdapter(
        ["mittified"], loader=loader, sleep=lambda s: None,
        session_state=state, session_applier=RecordingApplier())
    assert adapter.poll(FakeCtx()) == []
    assert adapter.halted is True
    assert "429" in adapter.halt_reason


def test_instagram_session_apply_failure_trips_breaker_no_poll(tmp_path):
    state = load_session_state(_write_session_state(tmp_path))
    loader = _ig_loader_with_stories()

    def failing_applier(_loader, _state):
        raise RuntimeError("no cookie jar on this loader")

    adapter = InstagramStoriesAdapter(
        ["mittified"], loader=loader, sleep=lambda s: None,
        session_state=state, session_applier=failing_applier)
    assert adapter.poll(FakeCtx()) == []
    assert adapter.circuit_open is True
    assert "session could not be applied" in adapter.blocked_reason
    # Never silently fell back to anonymous: no profile was read.
    assert loader.profile_calls == 0


def test_real_stories_loader_apply_session_sets_context_username(tmp_path):
    """Cookies alone do NOT log instaloader in (2026-12-06 bug).

    ``get_stories`` is ``@_requires_login`` and ``is_logged_in`` is
    just ``bool(context.username)`` — the old apply path set the
    cookies and stopped, so every live call raised
    LoginRequiredException before any request. The fix sets
    ``context.username`` from the session file's top-level
    ``username``. Real Instaloader construction only: no network.
    """
    state = load_session_state(
        _write_session_state(tmp_path, username="fixture-handle"))
    real = _RealStoriesLoader(InstaloaderLoader(), session_state=state)
    assert real.apply_session() == 1
    assert real._instaloader.context.username == "fixture-handle"
    assert real._instaloader.context.is_logged_in is True
    # Second apply is a no-op (already applied).
    assert real.apply_session() == 0


def test_real_stories_loader_wires_fail_fast_controller():
    """The stories loader's instaloader fails fast on a 429 too.

    Same unbounded 429 sleep as the posts adapter (2026-12-08):
    ``profile()`` for a cache-miss handle and the anonymous
    ``get_stories`` path both go through instaloader's ``get_json``.
    Real Instaloader construction only: no network.
    """
    from instagram import (
        INSTALOADER_REQUEST_TIMEOUT_S,
        FailFastRateController,
    )

    real = _RealStoriesLoader(InstaloaderLoader(), session_state=None)
    loader = real._ensure_instaloader()
    ctx = loader.context
    assert ctx.request_timeout == INSTALOADER_REQUEST_TIMEOUT_S
    assert isinstance(ctx._rate_controller, FailFastRateController)


def test_real_stories_loader_apply_session_without_username_raises(tmp_path):
    """A session file with no username is unusable, loudly.

    The username is never guessed: the loader raises SessionFileError
    and the adapter trips its breaker (never a silent anonymous poll).
    """
    state = load_session_state(_write_session_state(tmp_path))
    assert state.username is None
    real = _RealStoriesLoader(InstaloaderLoader(), session_state=state)
    with pytest.raises(SessionFileError, match="username"):
        real.apply_session()


# --- mobile reels_media transport (2026-12-06) --------------------------
#
# instaloader's web graphql endpoint returns the HTML app shell from
# this VM, so the session path uses the mobile reels_media API
# instead. Fixture JSON only here; the live endpoint was verified
# with the real session the same day (status ok).

_MOBILE_FIXTURE = {
    "reels": {
        "111": {"id": "111", "items": [
            {"id": "333111222444555_111", "taken_at": 1765000000,
             "expiring_at": 1765086400, "media_type": 1,
             "caption": {"text": "hello story"}},
            {"id": "333111222444556_111", "taken_at": 1765000100,
             "expiring_at": 1765086500, "media_type": 2,
             "caption": None},
        ]},
        "222": {"id": "222", "items": []},
    },
    "status": "ok",
}


def test_mobile_reels_to_stories_maps_photo_and_video():
    stories = mobile_reels_to_stories(_MOBILE_FIXTURE)
    assert len(stories) == 1  # reel 222 is empty, no story
    items = list(stories[0].get_items())
    assert len(items) == 2
    photo, video = items
    assert photo.mediaid == "333111222444555"
    assert video.mediaid == "333111222444556"
    assert photo.is_video is False
    assert video.is_video is True
    assert photo.caption == "hello story"
    assert video.caption == ""
    packet = storyitem_to_packet(photo, "mittified", now=NOW)
    assert packet.kind == "story"
    assert packet.source_url == (
        "https://www.instagram.com/stories/mittified/333111222444555/")
    assert packet.metrics["media_id"] == "333111222444555"
    assert packet.metrics["published"] == datetime.fromtimestamp(
        1765000000, tz=timezone.utc).isoformat()
    assert packet.metrics["expires_at"] == datetime.fromtimestamp(
        1765086400, tz=timezone.utc).isoformat()
    assert packet.metrics["is_video"] is False
    assert packet.text == "hello story"


def test_mobile_reels_to_stories_empty_and_malformed():
    assert mobile_reels_to_stories({}) == []
    assert mobile_reels_to_stories({"reels": {}}) == []
    assert mobile_reels_to_stories({"reels": {"1": {"items": [
        {"id": ""}, {"taken_at": 1}]}}}) == []
    assert mobile_reels_to_stories({"reels": None}) == []


class FakeMobileResponse:
    def __init__(self, status_code=200, payload=None, bad_json=False):
        self.status_code = status_code
        self._payload = payload
        self._bad_json = bad_json

    def json(self):
        if self._bad_json:
            raise ValueError("No JSON object could be decoded")
        return self._payload


class FakeMobileSession:
    """Records mobile API calls; returns a canned response."""

    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params,
                           "headers": headers, "timeout": timeout})
        return self.response


def _real_loader_with_fake_mobile_session(tmp_path, response):
    """Real _RealStoriesLoader, session applied, transport faked."""
    state = load_session_state(
        _write_session_state(tmp_path, username="fixture-handle"))
    real = _RealStoriesLoader(InstaloaderLoader(), session_state=state)
    assert real.apply_session() == 1
    fake = FakeMobileSession(response)
    real._instaloader.context._session = fake
    return real, fake


def test_real_stories_loader_get_stories_uses_mobile_api(tmp_path):
    real, fake = _real_loader_with_fake_mobile_session(
        tmp_path, FakeMobileResponse(200, _MOBILE_FIXTURE))
    stories = list(real.get_stories([111]))
    assert len(stories) == 1
    assert len(list(stories[0].get_items())) == 2
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["url"] == (
        "https://i.instagram.com/api/v1/feed/reels_media/")
    assert call["headers"]["X-IG-App-ID"] == "124024574287414"
    assert "X-IG-Device-ID" not in call["headers"]  # no ig_did cookie
    assert json.loads(call["params"]["reel_ids"]) == ["111"]


def test_real_stories_loader_mobile_429_raises_halt_exception(tmp_path):
    real, _fake = _real_loader_with_fake_mobile_session(
        tmp_path, FakeMobileResponse(429, {}))
    with pytest.raises(TooManyRequestsException):
        real.get_stories([111])


def test_real_stories_loader_mobile_login_fail_raises(tmp_path):
    real, _fake = _real_loader_with_fake_mobile_session(
        tmp_path, FakeMobileResponse(
            200, {"status": "fail", "message": "login_required"}))
    with pytest.raises(LoginRequiredException):
        real.get_stories([111])


def test_real_stories_loader_mobile_bad_json_raises(tmp_path):
    real, _fake = _real_loader_with_fake_mobile_session(
        tmp_path, FakeMobileResponse(200, None, bad_json=True))
    with pytest.raises(ConnectionException):
        real.get_stories([111])


def test_facebook_session_uses_browser_not_opener(tmp_path):
    state = load_session_state(_write_session_state(tmp_path))

    def opener(url):
        raise AssertionError("anonymous opener must not be used")

    browser = FakeFetchBrowser(lambda url: FB_WITH_ITEM_HTML)
    adapter = FacebookStoriesAdapter(
        ["duckybhaivlogs"], opener=opener, sleep=lambda s: None,
        min_interval_s=0, session_state=state, browser=browser)
    assert adapter.session_mode == "session"
    packets = adapter.poll(FakeCtx())
    assert len(packets) == 1 and packets[0].kind == "story"
    assert browser.calls == ["https://www.facebook.com/duckybhaivlogs"]
    assert adapter.halted is False


def test_facebook_session_halt_stops_remaining_pages(tmp_path):
    state = load_session_state(_write_session_state(tmp_path))

    def handler(url):
        if "duckybhaivlogs" in url:
            return FB_WITH_ITEM_HTML
        if "cnn" in url:
            raise SessionHaltError("HTTP 429 from facebook: halted")
        return FB_EMPTY_BUCKET_HTML

    browser = FakeFetchBrowser(handler)
    adapter = FacebookStoriesAdapter(
        ["duckybhaivlogs", "cnn", "ThePakistanConnect"],
        sleep=lambda s: None, min_interval_s=0,
        session_state=state, browser=browser)
    packets = adapter.poll(FakeCtx())
    assert len(packets) == 1  # page 1 collected before the halt
    assert adapter.halted is True
    assert "429" in adapter.halt_reason
    assert adapter.blocked_reason == adapter.halt_reason
    # Page 3 was never fetched: halt stops the adapter, no retry.
    assert len(browser.calls) == 2
    assert all("ThePakistanConnect" not in url for url in browser.calls)


def test_facebook_anonymous_keeps_opener_and_never_halts():
    adapter = FacebookStoriesAdapter(
        ["duckybhaivlogs"],
        opener=lambda url: FB_EMPTY_BUCKET_HTML, sleep=lambda s: None,
        min_interval_s=0)
    assert adapter.session_mode == "anonymous"
    assert adapter.poll(FakeCtx()) == []
    assert adapter.halted is False
    assert adapter.empty_buckets == ["duckybhaivlogs"]


def test_facebook_session_without_playwright_fails_surface(tmp_path):
    # Real SessionBrowser, no factory, Playwright not installed:
    # the surface fails loudly instead of silently going anonymous.
    state = load_session_state(_write_session_state(tmp_path))
    adapter = FacebookStoriesAdapter(
        ["duckybhaivlogs"], sleep=lambda s: None, min_interval_s=0,
        session_state=state)
    with pytest.raises(FacebookBlockedError,
                       match="session browser unavailable"):
        adapter.poll(FakeCtx())


def test_builders_pass_session_state_through(tmp_path):
    state = load_session_state(_write_session_state(tmp_path))
    ig = build_instagram_stories_adapters(
        FakeConfig({("mirrors", "instagram"): "mittified"}),
        session_state=state)
    assert len(ig) == 1 and ig[0].session_mode == "session"
    # An Instagram-only session is NOT a Facebook session: the FB
    # builder drops it and stays anonymous instead of taking the
    # Playwright session path and failing the surface (live 2026-12-07).
    fb = build_facebook_stories_adapters(
        FakeConfig({("facebook", "pages"): "duckybhaivlogs"}),
        session_state=state)
    assert len(fb) == 1 and fb[0].session_mode == "anonymous"
    # A session that DOES carry a facebook.com cookie stays a session.
    fb_state = load_session_state(_write_session_state(
        tmp_path, extra_cookies=[_FB_COOKIE]))
    fb2 = build_facebook_stories_adapters(
        FakeConfig({("facebook", "pages"): "duckybhaivlogs"}),
        session_state=fb_state)
    assert len(fb2) == 1 and fb2[0].session_mode == "session"


def test_facebook_builder_with_instagram_session_polls_anonymous(
        tmp_path):
    # The builder drops the foreign session, so the adapter polls
    # with its plain opener and never touches Playwright.
    state = load_session_state(_write_session_state(tmp_path))
    fb = build_facebook_stories_adapters(
        FakeConfig({("facebook", "pages"): "duckybhaivlogs"}),
        opener=lambda url: FB_EMPTY_BUCKET_HTML,
        session_state=state)
    assert len(fb) == 1
    adapter = fb[0]
    assert adapter.session_mode == "anonymous"
    assert adapter.poll(FakeCtx()) == []
    assert adapter.halted is False
    assert adapter.empty_buckets == ["duckybhaivlogs"]
    # No session -> anonymous, unchanged behaviour.
    ig_anon = build_instagram_stories_adapters(
        FakeConfig({("mirrors", "instagram"): "mittified"}))
    assert ig_anon[0].session_mode == "anonymous"


# --- stories fallback chain (2026-12-06) -----------------------------
#
# Adopted from the open-source instantgram bookmarklet (PR #55):
# an empty reels_media answer is not an answer — it falls through
# to the web app's own GraphQL story query, then to the legacy
# query_hash reel query. Fixtures mirror the captured shapes only;
# the live endpoints were probed the same day (reels_media status
# ok, lsd/dtsg tokens present on the session home page,
# web_profile_info 429 / topsearch 404 under the current throttle,
# so live proof of the chain itself waits for the next sweep).

_POLARIS_FIXTURE = {
    "data": {"xdt_api__v1__feed__reels_media": {"reels_media": [
        {"user": {"pk": "111"}, "items": [
            {"id": "444555666777888_111", "taken_at": 1765000000,
             "expiring_at": 1765086400, "media_type": 1,
             "caption": {"text": "polaris story"}},
        ]},
    ]}},
}

_LEGACY_FIXTURE = {
    "data": {"reels_media": [
        {"user": {"pk": "111"}, "items": [
            {"id": "555666777888999", "taken_at_timestamp": 1765000000,
             "is_video": True, "display_resources": [
                 {"src": "https://example.invalid/pic.jpg"}],
             "video_resources": [
                 {"src": "https://example.invalid/vid.mp4"}]},
        ]},
    ]},
}

_EMPTY_REELS = {"reels": {}, "status": "ok"}

_HOME_HTML_WITH_TOKENS = (
    '<html><script type="application/json">'
    '"LSD",[],{"token":"lsd-fixture"}'
    '</script><script type="application/json">'
    '"DTSGInitialData",[],{"token":"dtsg-fixture"}'
    '</script></html>')

# Live 2026-12-07: the instaloader session's home page carried lsd
# but no DTSGInitialData — Polaris kept skipping on "no tokens"
# while the same page via a plain session carried both.
_HOME_HTML_LSD_ONLY = (
    '<html><script type="application/json">'
    '"LSD",[],{"token":"lsd-fixture"}'
    '</script></html>')

_PROFILE_PAGE_HTML = (
    '<html><script type="application/json">'
    '{"page_logging":{"name":"ProfilePage","params":'
    '{"username":"somehandle","profile_id":"555"}}}'
    '</script></html>')

_LOGIN_SHELL_HTML = (
    '<html><script type="application/json">'
    '{"page_logging":{"name":"httpErrorPage","params":{}},'
    '"page_type":"LOGIN"}'
    '</script></html>')


def test_polaris_reels_to_stories_maps_items():
    stories = polaris_reels_to_stories(_POLARIS_FIXTURE)
    assert len(stories) == 1
    items = list(stories[0].get_items())
    assert len(items) == 1
    assert items[0].mediaid == "444555666777888"
    assert items[0].caption == "polaris story"
    assert items[0].is_video is False


def test_polaris_reels_to_stories_empty_and_malformed():
    assert polaris_reels_to_stories({}) == []
    assert polaris_reels_to_stories({"data": {}}) == []
    assert polaris_reels_to_stories(
        {"data": {"xdt_api__v1__feed__reels_media": {
            "reels_media": []}}}) == []
    assert polaris_reels_to_stories(
        {"data": {"xdt_api__v1__feed__reels_media": None}}) == []


def test_legacy_reels_to_stories_normalizes_web_items():
    stories = legacy_reels_to_stories(_LEGACY_FIXTURE)
    assert len(stories) == 1
    items = list(stories[0].get_items())
    assert len(items) == 1
    assert items[0].mediaid == "555666777888999"
    assert items[0].is_video is True
    assert items[0].date_utc == datetime.fromtimestamp(
        1765000000, tz=timezone.utc)


def test_legacy_reels_to_stories_empty_and_malformed():
    assert legacy_reels_to_stories({}) == []
    assert legacy_reels_to_stories({"data": {}}) == []
    assert legacy_reels_to_stories(
        {"data": {"reels_media": [{"items": [{"id": ""}]}]}}) == []


def test_profile_id_from_page_reads_route_only():
    assert _profile_id_from_page(_PROFILE_PAGE_HTML) == "555"
    assert _profile_id_from_page(_LOGIN_SHELL_HTML) is None
    # A bare "id" field is the VIEWER, never the route target.
    assert _profile_id_from_page(
        '{"viewer":{"id":"71962570807"}}') is None
    assert _profile_id_from_page("") is None


class FakeChainResponse:
    def __init__(self, status_code=200, payload=None, text="",
                 bad_json=False):
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self._bad_json = bad_json

    def json(self):
        if self._bad_json:
            raise ValueError("No JSON object could be decoded")
        return self._payload


class FakeChainSession:
    """Routes get/post by URL substring; records every call."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def _route(self, url):
        for needle, resp in self.routes:
            if needle in url:
                return resp
        raise AssertionError(f"unexpected URL: {url}")

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"method": "GET", "url": url,
                           "params": params, "headers": headers})
        return self._route(url)

    def post(self, url, data=None, headers=None, timeout=None):
        self.calls.append({"method": "POST", "url": url,
                           "data": data, "headers": headers})
        return self._route(url)


def _chain_loader(tmp_path, routes, username="fixture-handle",
                  cookies=None):
    """Real _RealStoriesLoader, session applied, transport faked."""
    data = {
        "cookies": [
            {"name": "sessionid", "value": "fixture-sessionid",
             "domain": ".instagram.com", "path": "/",
             "expires": -1, "secure": True, "httpOnly": True},
        ],
        "origins": [],
        "username": username,
    }
    for name, value in (cookies or {}).items():
        data["cookies"].append(
            {"name": name, "value": value, "domain": ".instagram.com",
             "path": "/", "expires": -1, "secure": True,
             "httpOnly": False})
    path = tmp_path / "storage_state.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    state = load_session_state(str(path))
    real = _RealStoriesLoader(InstaloaderLoader(), session_state=state)
    assert real.apply_session() >= 1
    fake = FakeChainSession(routes)
    real._instaloader.context._session = fake
    # The plain-session token retry must use the same fake
    # transport, never the live network.
    real._new_plain_session = lambda: fake
    return real, fake


def _chain_routes(polaris=None, legacy=None, tokens=True):
    routes = [
        ("feed/reels_media",
         FakeChainResponse(200, _EMPTY_REELS)),
        ("instagram.com/api/graphql",
         FakeChainResponse(200, polaris)),
        ("graphql/query",
         FakeChainResponse(200, legacy)),
        ("instagram.com/",
         FakeChainResponse(
             200, None,
             text=_HOME_HTML_WITH_TOKENS if tokens else "<html></html>")),
    ]
    return routes


def test_get_stories_falls_back_to_polaris_when_reels_empty(tmp_path):
    real, fake = _chain_loader(
        tmp_path, _chain_routes(polaris=_POLARIS_FIXTURE),
        cookies={"csrftoken": "csrf-fixture"})
    stories = list(real.get_stories([111]))
    assert len(stories) == 1
    items = list(stories[0].get_items())
    assert len(items) == 1
    assert items[0].mediaid == "444555666777888"
    posts = [c for c in fake.calls if c["method"] == "POST"]
    assert len(posts) == 1
    assert posts[0]["url"] == "https://www.instagram.com/api/graphql"
    assert posts[0]["data"]["doc_id"] == "28449850404637481"
    assert posts[0]["data"]["fb_api_req_friendly_name"] == (
        "PolarisStoriesV3ReelPageStandaloneQuery")
    variables = json.loads(posts[0]["data"]["variables"])
    assert variables["reel_ids_arr"] == ["111"]
    assert variables["media_id"] is None
    assert posts[0]["headers"]["X-FB-LSD"] == "lsd-fixture"
    assert posts[0]["headers"]["X-CSRFToken"] == "csrf-fixture"
    assert posts[0]["headers"]["X-IG-App-ID"] == "936619743392459"
    # The legacy step never ran: Polaris answered.
    assert not any("graphql/query" in c["url"] for c in fake.calls)


def test_get_stories_falls_back_to_legacy_when_polaris_empty(tmp_path):
    real, fake = _chain_loader(
        tmp_path,
        _chain_routes(
            polaris={"data": {"xdt_api__v1__feed__reels_media": {
                "reels_media": []}}},
            legacy=_LEGACY_FIXTURE),
        cookies={"csrftoken": "csrf-fixture"})
    stories = list(real.get_stories([111]))
    assert len(stories) == 1
    items = list(stories[0].get_items())
    assert items[0].mediaid == "555666777888999"
    legacy_calls = [c for c in fake.calls
                    if "graphql/query" in c["url"]]
    assert len(legacy_calls) == 1
    assert "303a4ae99711322310f25250d988f3b7" in legacy_calls[0]["url"]


def test_get_stories_empty_after_all_fallbacks(tmp_path):
    real, _fake = _chain_loader(
        tmp_path,
        _chain_routes(
            polaris={"data": {"xdt_api__v1__feed__reels_media": {
                "reels_media": []}}},
            legacy={"data": {"reels_media": []}}),
        cookies={"csrftoken": "csrf-fixture"})
    assert list(real.get_stories([111])) == []
    assert real._fallback_notes == [
        "reels_media empty", "polaris empty/unavailable",
        "legacy empty/unavailable"]


def test_get_stories_polaris_skipped_without_tokens(tmp_path):
    real, fake = _chain_loader(
        tmp_path, _chain_routes(polaris=_POLARIS_FIXTURE, tokens=False),
        cookies={"csrftoken": "csrf-fixture"})
    # Polaris has items in the fixture but no tokens were found,
    # so no POST happens and the empty legacy answer stands.
    assert list(real.get_stories([111])) == []
    assert not any(c["method"] == "POST" for c in fake.calls)
    assert "polaris skipped: no tokens" in real._fallback_notes


def test_get_stories_polaris_retries_plain_session_when_dtsg_missing(
        tmp_path):
    # Live 2026-12-07: the instaloader session's home page carried
    # lsd but no DTSGInitialData. The plain retry must supply the
    # missing dtsg so Polaris fires instead of being skipped.
    routes = _chain_routes(polaris=_POLARIS_FIXTURE)
    routes[3] = ("instagram.com/",
                 FakeChainResponse(200, None, text=_HOME_HTML_LSD_ONLY))
    real, fake = _chain_loader(
        tmp_path, routes, cookies={"csrftoken": "csrf-fixture"})
    plain = FakeChainSession([
        ("instagram.com/",
         FakeChainResponse(200, None, text=_HOME_HTML_WITH_TOKENS))])
    real._new_plain_session = lambda: plain
    stories = list(real.get_stories([111]))
    assert len(stories) == 1
    assert list(stories[0].get_items())[0].mediaid == "444555666777888"
    posts = [c for c in fake.calls if c["method"] == "POST"]
    assert len(posts) == 1
    assert posts[0]["data"]["doc_id"] == "28449850404637481"
    assert "polaris skipped: no tokens" not in real._fallback_notes
    assert any(c["method"] == "GET" and "instagram.com/" in c["url"]
               for c in plain.calls)


def test_get_stories_polaris_html_shell_falls_through(tmp_path):
    routes = _chain_routes(legacy=_LEGACY_FIXTURE)
    routes[1] = ("instagram.com/api/graphql",
                 FakeChainResponse(200, None, bad_json=True))
    real, _fake = _chain_loader(
        tmp_path, routes, cookies={"csrftoken": "csrf-fixture"})
    stories = list(real.get_stories([111]))
    assert len(stories) == 1
    assert list(stories[0].get_items())[0].mediaid == "555666777888999"
    assert "polaris returned non-JSON (app shell)" in (
        real._fallback_notes)


class _RaisingBase:
    def __init__(self, exc):
        self._exc = exc

    def profile(self, username):
        raise self._exc


class _ReturningBase:
    """Base whose profile() returns a fixed profile object."""

    def __init__(self, userid, is_private=False):
        self._userid = userid
        self._is_private = is_private
        self.calls = []

    def profile(self, username):
        self.calls.append(username)
        return FakeProfile(self._userid, self._is_private)


def _profile_loader(tmp_path, routes, username="fixture-handle",
                    cookies=None, base=None):
    data = {
        "cookies": [
            {"name": "sessionid", "value": "fixture-sessionid",
             "domain": ".instagram.com", "path": "/",
             "expires": -1, "secure": True, "httpOnly": True},
        ],
        "origins": [],
        "username": username,
    }
    for name, value in (cookies or {}).items():
        data["cookies"].append(
            {"name": name, "value": value, "domain": ".instagram.com",
             "path": "/", "expires": -1, "secure": True,
             "httpOnly": False})
    path = tmp_path / "storage_state.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    state = load_session_state(str(path))
    real = _RealStoriesLoader(
        base if base is not None else _RaisingBase(
            ConnectionException("profile blocked")),
        session_state=state)
    assert real.apply_session() >= 1
    fake = FakeChainSession(routes)
    real._instaloader.context._session = fake
    return real, fake


def _write_userid_cache(tmp_path, mapping):
    path = tmp_path / "instagram_userids.json"
    path.write_text(json.dumps(mapping), encoding="utf-8")
    return str(path)


def test_profile_falls_back_to_session_page_route(tmp_path):
    real, fake = _profile_loader(tmp_path, [
        ("instagram.com/somehandle/",
         FakeChainResponse(200, None, text=_PROFILE_PAGE_HTML)),
    ])
    profile = real.profile("somehandle")
    assert profile.userid == "555"
    assert profile.is_private is False
    assert fake.calls[0]["url"] == (
        "https://www.instagram.com/somehandle/")


def test_profile_falls_back_to_web_profile_info(tmp_path):
    real, _fake = _profile_loader(tmp_path, [
        ("instagram.com/somehandle/",
         FakeChainResponse(200, None, text=_LOGIN_SHELL_HTML)),
        ("web_profile_info",
         FakeChainResponse(200, {"data": {"user": {
             "id": "777", "username": "somehandle",
             "is_private": True}}})),
    ])
    profile = real.profile("somehandle")
    assert profile.userid == "777"
    assert profile.is_private is True


def test_profile_rejects_session_own_uid_for_other_handle(tmp_path):
    # The page carries only the viewer's own id for another
    # handle: the guard must skip it and keep falling through.
    own_uid_html = (
        '<html><script type="application/json">'
        '{"page_logging":{"name":"ProfilePage","params":'
        '{"username":"other","profile_id":"999"}}}'
        '</script></html>')
    real, _fake = _profile_loader(
        tmp_path, [
            ("instagram.com/other/",
             FakeChainResponse(200, None, text=own_uid_html)),
            ("web_profile_info",
             FakeChainResponse(200, {"data": {"user": {
                 "id": "555", "username": "other",
                 "is_private": False}}})),
        ],
        cookies={"ds_user_id": "999"})
    profile = real.profile("other")
    assert profile.userid == "555"


def test_profile_re_raises_when_all_resolution_fails(tmp_path):
    real, _fake = _profile_loader(tmp_path, [
        ("instagram.com/somehandle/",
         FakeChainResponse(200, None, text=_LOGIN_SHELL_HTML)),
        ("web_profile_info",
         FakeChainResponse(429, None)),
        ("topsearch",
         FakeChainResponse(200, {"users": []})),
    ])
    with pytest.raises(ConnectionException, match="profile blocked"):
        real.profile("somehandle")


# --- userid cache (2026-12-07) --------------------------------------
#
# A handle's numeric id never changes: resolve it once, store it
# beside the session file, and never hit the profile endpoints
# again. The lookups are what Instagram throttles; the story
# endpoints keep answering even for a flagged session.

def test_profile_uses_cached_userid_without_network(tmp_path):
    _write_userid_cache(tmp_path, {
        "somehandle": {"userid": "555", "is_private": False,
                       "resolved_at": "2026-12-07T00:00:00+00:00"}})
    real, fake = _profile_loader(tmp_path, [])
    profile = real.profile("somehandle")
    assert profile.userid == "555"
    assert profile.is_private is False
    assert fake.calls == []  # base never called, no HTTP at all


def test_profile_caches_base_resolution_and_persists(tmp_path):
    base = _ReturningBase(666)
    real, _fake = _profile_loader(tmp_path, [], base=base)
    assert real.profile("somehandle").userid == 666
    assert base.calls == ["somehandle"]
    # The file on disk now carries it: a fresh loader (whose base
    # always raises) still resolves from the cache alone.
    saved = json.loads(
        (tmp_path / "instagram_userids.json").read_text(
            encoding="utf-8"))
    assert saved["somehandle"]["userid"] == "666"
    real2, fake2 = _profile_loader(tmp_path, [])
    assert real2.profile("somehandle").userid == "666"
    assert fake2.calls == []


def test_profile_caches_fallback_resolution(tmp_path):
    real, _fake = _profile_loader(tmp_path, [
        ("instagram.com/somehandle/",
         FakeChainResponse(200, None, text=_PROFILE_PAGE_HTML)),
    ])
    assert real.profile("somehandle").userid == "555"
    saved = json.loads(
        (tmp_path / "instagram_userids.json").read_text(
            encoding="utf-8"))
    assert saved["somehandle"]["userid"] == "555"


def test_profile_never_caches_session_own_uid_for_other_handle(
        tmp_path):
    own_uid_html = (
        '<html><script type="application/json">'
        '{"page_logging":{"name":"ProfilePage","params":'
        '{"username":"other","profile_id":"999"}}}'
        '</script></html>')
    real, _fake = _profile_loader(
        tmp_path, [
            ("instagram.com/other/",
             FakeChainResponse(200, None, text=own_uid_html)),
            ("web_profile_info",
             FakeChainResponse(200, {"data": {"user": {
                 "id": "555", "username": "other",
                 "is_private": False}}})),
        ],
        cookies={"ds_user_id": "999"})
    assert real.profile("other").userid == "555"
    saved = json.loads(
        (tmp_path / "instagram_userids.json").read_text(
            encoding="utf-8"))
    assert saved["other"]["userid"] == "555"
    assert "999" not in {v["userid"] for v in saved.values()}


def test_userid_cache_load_ignores_bad_entries(tmp_path):
    path = _write_userid_cache(tmp_path, {
        "good": {"userid": "111", "is_private": False},
        "bad-id": {"userid": "not-a-number"},
        "empty": {"userid": ""},
        "not-a-dict": "555",
    })
    loaded = _load_userid_cache(path)
    assert list(loaded) == ["good"]
    assert loaded["good"]["userid"] == "111"
    assert _load_userid_cache(str(tmp_path / "missing.json")) == {}
    assert _load_userid_cache(None) == {}


def test_userid_cache_save_roundtrip(tmp_path):
    path = str(tmp_path / "instagram_userids.json")
    assert _save_userid_cache(path, {
        "SomeHandle": {"userid": "222", "is_private": True,
                       "resolved_at": "2026-12-07T00:00:00+00:00"}})
    assert _load_userid_cache(path)["somehandle"]["userid"] == "222"
    assert _save_userid_cache(None, {}) is False
