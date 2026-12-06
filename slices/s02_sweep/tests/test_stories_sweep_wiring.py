"""Stories adapters wired into the sweep — runner-level tests.

Proves (offline, fakes only) that the sweep actually runs the IG/FB
stories adapters: the runner's per-(surface, source) dedupe must NOT
skip them after the posts adapters (they carry their own feed_url
dedupe keys), story packets land in the store, and the anonymous
default (no session file) keeps the sweep green — an IG login wall
trips the adapter's own breaker, an empty FB bucket is not a
failure. No network, no real handles, no session file.
"""

import json
import os
from datetime import datetime, timezone

import pytest

from mittified_monitor.core.models import AssetPacket
from stories import (
    FacebookStoriesAdapter,
    InstagramStoriesAdapter,
    build_facebook_stories_adapters,
    build_instagram_stories_adapters,
)
from sweep import SweepRunner

NOW = "2026-12-06T07:00:00+00:00"


def _read_jsonl(base, name):
    path = os.path.join(base, f"{name}.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class FakeStoryItem:
    def __init__(self, mediaid="333111222444555", caption="hello story"):
        self.mediaid = mediaid
        self.caption = caption
        self.date_utc = datetime(2026, 12, 6, 5, 0, 0,
                                 tzinfo=timezone.utc)
        self.expiring_utc = None
        self.is_video = False
        self.shortcode = "C0xStory"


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


FB_EMPTY_BUCKET_HTML = (
    '<html><body>'
    '"story_bucket":{"nodes":[{"should_show_close_friend_badge":false,'
    '"id":"111222333444555","first_story_to_show":null}]},'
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


class FakePostsAdapter:
    """One post packet per poll; source is the surface name (like the
    real posts adapters, which carry no feed_url)."""

    def __init__(self, surface, handle):
        self.surface = surface
        self._handle = handle

    def poll(self, ctx):
        return [AssetPacket(
            packet_id=f"post-{self.surface}-1",
            source_url=f"https://example.com/{self.surface}/1",
            captured_at=NOW,
            creator_handle=self._handle,
            platform=self.surface,
            kind="post",
            text="a post",
        )]


class FakeConfig:
    def __init__(self, mapping):
        self._mapping = mapping

    def get(self, section, key, fallback=""):
        return self._mapping.get((section, key), fallback)


def _ig_stories_adapter():
    loader = FakeStoriesLoader(
        {"mittified": FakeProfile(userid=1)},
        [FakeStory([FakeStoryItem(), FakeStoryItem("999888777666555")])])
    return InstagramStoriesAdapter(["mittified"], loader=loader,
                                   sleep=lambda s: None)


def _fb_stories_adapter(opener=None):
    return FacebookStoriesAdapter(
        ["duckybhaivlogs"],
        opener=opener or (lambda url: FB_WITH_ITEM_HTML),
        sleep=lambda s: None, min_interval_s=0)


def test_stories_adapters_have_runner_dedupe_keys():
    # The runner dedupes by (surface, source); the posts adapters'
    # source IS the surface name, so the stories adapters need their
    # own feed_url keys or the runner would skip them as the same feed
    # (same pattern as tiktok-stories / tiktok-comments).
    assert InstagramStoriesAdapter.feed_url == "instagram-stories"
    assert FacebookStoriesAdapter.feed_url == "facebook-stories"
    assert InstagramStoriesAdapter.feed_url != "instagram"
    assert FacebookStoriesAdapter.feed_url != "facebook"


def test_sweep_runs_both_story_adapters_and_stores_story_packets(tmp_path):
    runner = SweepRunner(base=str(tmp_path))
    report = runner.run([_ig_stories_adapter(), _fb_stories_adapter()],
                        now=NOW)
    assert report.total_packets == 3
    assert report.failed_surfaces == []
    assert [o.surface for o in report.outcomes] == ["instagram", "facebook"]
    assert all(o.status == "ok" for o in report.outcomes)
    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 3
    assert all(p["kind"] == "story" for p in stored)
    assert {p["platform"] for p in stored} == {"instagram", "facebook"}


def test_sweep_does_not_skip_stories_after_posts_adapters(tmp_path):
    # The dedupe proof: a posts adapter (source = surface name) and
    # the stories adapter (source = its feed_url) on the SAME surface
    # must both poll in one pass.
    runner = SweepRunner(base=str(tmp_path))
    report = runner.run([
        FakePostsAdapter("instagram", "@mittified"),
        _ig_stories_adapter(),
        FakePostsAdapter("facebook", "duckybhaivlogs"),
        _fb_stories_adapter(),
    ], now=NOW)
    assert report.total_packets == 5  # 1 IG post + 2 IG stories
    #   + 1 FB post + 1 FB story
    assert report.failed_surfaces == []
    stored = _read_jsonl(str(tmp_path), "packets")
    kinds = sorted(p["kind"] for p in stored)
    assert kinds == ["post", "post", "story", "story", "story"]
    assert len([p for p in stored if p["kind"] == "story"]) == 3


def test_sweep_anonymous_ig_login_wall_does_not_fail_sweep(tmp_path):
    loader = FakeStoriesLoader(
        {"mittified": FakeProfile(userid=1)},
        _exc("LoginRequiredException", "Login required."))
    adapter = InstagramStoriesAdapter(["mittified"], loader=loader,
                                      sleep=lambda s: None)
    assert adapter.session_mode == "anonymous"
    runner = SweepRunner(base=str(tmp_path))
    report = runner.run([adapter], now=NOW)
    assert report.total_packets == 0
    assert report.failed_surfaces == []
    assert [o.surface for o in report.outcomes] == ["instagram"]
    assert adapter.circuit_open is True


def test_sweep_anonymous_fb_empty_bucket_is_not_a_failure(tmp_path):
    adapter = FacebookStoriesAdapter(
        ["duckybhaivlogs"],
        opener=lambda url: FB_EMPTY_BUCKET_HTML,
        sleep=lambda s: None, min_interval_s=0)
    assert adapter.session_mode == "anonymous"
    runner = SweepRunner(base=str(tmp_path))
    report = runner.run([adapter], now=NOW)
    assert report.total_packets == 0
    assert report.failed_surfaces == []
    assert adapter.empty_buckets == ["duckybhaivlogs"]


def test_builders_default_to_anonymous_without_session_file():
    ig = build_instagram_stories_adapters(
        FakeConfig({("mirrors", "instagram"): "mittified, duckybhai"}))
    assert len(ig) == 1
    assert ig[0].session_mode == "anonymous"
    assert ig[0].feed_url == "instagram-stories"
    fb = build_facebook_stories_adapters(
        FakeConfig({("facebook", "pages"): "duckybhaivlogs"}))
    assert len(fb) == 1
    assert fb[0].session_mode == "anonymous"
    assert fb[0].feed_url == "facebook-stories"


def test_package_form_imports_work_as_production_uses_them():
    """Regression: stories.py's inline imports used the bare form
    (``from facebook import ...``), which resolves in slice tests
    (slice dir on sys.path) but NOT under ``python -m`` (only
    ``slices/`` is on sys.path, so only ``s02_sweep.facebook``
    resolves) — the first live wired sweep died on it. The dual
    import must resolve through the package form here."""
    import os
    import sys

    slices_dir = os.path.normpath(os.path.join(
        os.path.dirname(__file__), "..", ".."))
    if slices_dir not in sys.path:
        sys.path.insert(0, slices_dir)
    from s02_sweep.facebook import pages_from_config
    from s02_sweep.instagram import InstaloaderLoader
    from s02_sweep.stories import (
        build_facebook_stories_adapters as pkg_build_fb)

    assert callable(pages_from_config)
    assert InstaloaderLoader is not None
    adapters = pkg_build_fb(
        FakeConfig({("facebook", "pages"): "duckybhaivlogs"}))
    assert len(adapters) == 1
    assert adapters[0].pages == ["duckybhaivlogs"]
