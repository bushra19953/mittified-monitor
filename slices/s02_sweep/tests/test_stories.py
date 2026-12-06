"""Stories adapter tests — fixture/fake data only, no network.

The live verdict (2026-12-06, re-probed same day) is that story
CONTENT on both surfaces is login-blocked, so these tests prove the
CODE paths with fakes: the Instagram mapping (so a future unblock
works), the login-required circuit breaker, and the Facebook bucket
parsing — including the corrected 2026-12-06 finding that a
non-null ``first_story_to_show`` means a LIVE story whose content
is gated (recorded, never packetized), while an empty bucket means
no live story right now (not a block). No real handles, no real
bucket ids, no instaloader calls.
"""

from datetime import datetime, timezone

import pytest

from stories import (
    FACEBOOK_BLOCKED_REASON,
    FacebookStoriesAdapter,
    InstagramStoriesAdapter,
    _decode_story_id,
    build_facebook_stories_adapters,
    build_instagram_stories_adapters,
    extract_facebook_story_bucket,
    facebook_storyitem_to_packet,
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
