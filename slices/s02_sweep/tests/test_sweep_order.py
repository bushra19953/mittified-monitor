"""Sweep adapter order: Bushra's source priority, stories first.

Bushra's order (2026-12-09, corrects the earlier ranking that had
news #2): YouTube > Instagram > TikTok > X > Facebook > News >
Reddit > Podcasts. Source accounts first, generic internet last;
news corroborates but never originates.

Stories run before the slow feeds (live 2026-12-07: the IG stories
adapter was appended last and the 900s budget ran out first, so the
pipeline run skipped it — "time budget reached" — and proved nothing
about live stories). Stories are ephemeral (24h) and do not depend
on this pass's store, so they run first as a block, ordered by the
same priority within it (IG > TikTok > FB).

Comments run right after their own surface's feeds (they read this
pass's fresh video/clip ids from the store) — the 2026-12-06 rule was
"comments after all feeds", but only "after their own surface's
feeds" is what the dependency actually needs, and running them last
would starve the #1 surface's comments behind the #8 surface's feeds
when the budget binds.

The test runs the real ``_run_sweep`` construction against a scratch
data dir with a fake runner that records adapter order and never
polls — fully offline.
"""

import os

import pytest

import mittified_monitor.__main__ as main_module
from s02_sweep.config import cfg_list, default_config
from s02_sweep.sweep import SURFACE_PRIORITY

_CONFIG = """[sweep]
time_budget_seconds = 900
max_items_per_surface = 50
max_items_total = 200

[mirrors]
youtube = https://www.youtube.com/feeds/videos.xml?channel_id=UCtest
news = https://example.com/news.xml
instagram = duckybhai, shahmeershah
reddit = Pakistan
podcasts = https://example.com/pod.xml

[x]
handles = duckybhai

[tiktok]
handles = duckybhai

[facebook]
pages = somepage
"""


class _FakeReport:
    def __init__(self):
        self.outcomes = []
        self.total_packets = 0
        self.blocked = 0
        self.failed_surfaces = None


class _RecordingRunner:
    """Stand-in for SweepRunner: records adapter order, polls nothing."""

    seen_orders: list = []

    def __init__(self, base=None, **kwargs):
        self.base = base

    def run(self, adapters):
        order = [(type(a).__name__, getattr(a, "surface", ""),
                  getattr(a, "feed_url", "")) for a in adapters]
        _RecordingRunner.seen_orders.append(order)
        return _FakeReport()


@pytest.fixture(autouse=True)
def _reset_recorder():
    _RecordingRunner.seen_orders.clear()
    yield
    _RecordingRunner.seen_orders.clear()


def _build_order(tmp_path, monkeypatch):
    data_dir = tmp_path / "data_live"
    data_dir.mkdir()
    (data_dir / "config.ini").write_text(_CONFIG, encoding="utf-8")
    monkeypatch.setenv("MITTIFIED_DATA", str(data_dir))
    monkeypatch.setattr("s02_sweep.sweep.SweepRunner",
                        _RecordingRunner)
    assert main_module._run_sweep() == 0
    assert len(_RecordingRunner.seen_orders) == 1
    return _RecordingRunner.seen_orders[0]


def test_sweep_follows_bushra_source_priority(tmp_path, monkeypatch):
    """Feeds + comments run in Bushra's order (2026-12-09).

    Stories first as a block (IG > TikTok > FB within it), then the
    feeds in YouTube > Instagram > TikTok > X > Facebook > News >
    Reddit > Podcasts, with each comments adapter right after its own
    surface's feeds.
    """
    order = _build_order(tmp_path, monkeypatch)
    names = [f"{cls}:{surface}:{url}" for cls, surface, url in order]

    stories = [i for i, (_, _, url) in enumerate(order)
               if url in ("instagram-stories", "facebook-stories",
                          "tiktok-stories")]
    assert stories, f"no stories adapters built: {names}"
    # Stories first as a block, ordered by the same priority within it.
    assert stories == list(range(len(stories))), \
        f"stories not first: {names}"
    assert [order[i][1] for i in stories] == [
        "instagram", "tiktok", "facebook"], f"stories misordered: {names}"

    feeds = [(i, surface) for i, (_, surface, _) in enumerate(order)
             if i not in stories]
    # First-appearance surface order of the feeds is her priority.
    seen = []
    for _, surface in feeds:
        if surface not in seen:
            seen.append(surface)
    assert seen == SURFACE_PRIORITY, f"feed order wrong: {seen} vs " \
        f"{SURFACE_PRIORITY} (full order: {names})"

    # Comments run right after their own surface's feeds.
    surfaces = [s for _, s, _ in order]
    yt_feeds = [i for i, s in enumerate(surfaces)
                if s == "youtube" and "Comments" not in order[i][0]]
    yt_comments = [i for i, (cls, s, _) in enumerate(order)
                   if cls == "YoutubeCommentsAdapter"]
    assert yt_comments, f"no youtube comments adapter: {names}"
    assert min(yt_comments) > max(yt_feeds), \
        f"youtube comments not after youtube feeds: {names}"
    tt_feeds = [i for i, s in enumerate(surfaces)
                if s == "tiktok" and "Comments" not in order[i][0]
                and "Stories" not in order[i][0]]
    tt_comments = [i for i, (cls, s, _) in enumerate(order)
                   if cls == "TikTokCommentsAdapter"]
    assert tt_comments, f"no tiktok comments adapter: {names}"
    assert min(tt_comments) > max(tt_feeds), \
        f"tiktok comments not after tiktok feeds: {names}"


def test_stories_adapters_run_before_feeds(tmp_path, monkeypatch):
    order = _build_order(tmp_path, monkeypatch)
    names = [f"{cls}:{url}" for cls, _, url in order]

    stories = [i for i, (_, _, url) in enumerate(order)
               if url in ("instagram-stories", "facebook-stories",
                          "tiktok-stories")]
    assert stories, f"no stories adapters built: {names}"
    # Every stories adapter precedes every feed adapter.
    feeds = [i for i, (cls, _, _) in enumerate(order)
             if cls in ("RssAdapter", "FxTwitterAdapter", "TikTokAdapter",
                        "InstaloaderAdapter", "FacebookAdapter",
                        "ArcticShiftAdapter")]
    assert feeds, f"no feed adapters built: {names}"
    assert max(stories) < min(feeds), f"stories not first: {names}"


def test_default_config_surfaces_match_priority():
    """[sweep] surfaces in the shipped defaults is her order.

    The config key documents the order; sweep.py SURFACE_PRIORITY
    enforces it. The two must stay in sync.
    """
    assert cfg_list(default_config(), "sweep", "surfaces") == \
        SURFACE_PRIORITY


def test_pipeline_parser_accepts_skip_sweep():
    """--skip-sweep rebuilds over saved packets (2026-12-08 recovery).

    A sweep killed mid-pass (the evening run hung in the Instagram
    posts adapter) leaves fresh packets on disk with the downstream
    stages never run; the rebuild must be able to run without
    re-fetching. Parser-level only — the stages themselves are
    covered by their own slice tests.
    """
    parser = main_module._build_parser()
    args = parser.parse_args(["--pipeline", "--skip-sweep"])
    assert args.pipeline is True
    assert args.skip_sweep is True
    plain = parser.parse_args(["--pipeline"])
    assert plain.skip_sweep is False
    assert parser.parse_args(["--sweep"]).skip_sweep is False
