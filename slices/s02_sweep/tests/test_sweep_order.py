"""Sweep adapter order: stories run before the slow feeds.

Live 2026-12-07: the IG stories adapter was appended last and the
900s budget ran out first, so the pipeline run skipped it ("time
budget reached") and proved nothing about live stories. Stories are
ephemeral (24h) and do not depend on this pass's store, so they run
first; comments stay after the feeds (they read this pass's fresh
video/clip ids from the store).

The test runs the real ``_run_sweep`` construction against a scratch
data dir with a fake runner that records adapter order and never
polls — fully offline.
"""

import os

import pytest

import mittified_monitor.__main__ as main_module

_CONFIG = """[sweep]
time_budget_seconds = 900
max_items_per_surface = 50
max_items_total = 200

[mirrors]
youtube = https://www.youtube.com/feeds/videos.xml?channel_id=UCtest
news = https://example.com/news.xml
instagram = duckybhai, shahmeershah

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
        order = [(type(a).__name__, getattr(a, "feed_url", ""))
                 for a in adapters]
        _RecordingRunner.seen_orders.append(order)
        return _FakeReport()


@pytest.fixture(autouse=True)
def _reset_recorder():
    _RecordingRunner.seen_orders.clear()
    yield
    _RecordingRunner.seen_orders.clear()


def test_stories_adapters_run_before_feeds(tmp_path, monkeypatch):
    data_dir = tmp_path / "data_live"
    data_dir.mkdir()
    (data_dir / "config.ini").write_text(_CONFIG, encoding="utf-8")
    monkeypatch.setenv("MITTIFIED_DATA", str(data_dir))
    monkeypatch.setattr("s02_sweep.sweep.SweepRunner",
                        _RecordingRunner)
    assert main_module._run_sweep() == 0
    assert len(_RecordingRunner.seen_orders) == 1
    order = _RecordingRunner.seen_orders[0]
    names = [f"{cls}:{url}" for cls, url in order]

    stories = [i for i, (_, url) in enumerate(order)
               if url in ("instagram-stories", "facebook-stories",
                          "tiktok-stories")]
    assert stories, f"no stories adapters built: {names}"
    # Every stories adapter precedes every feed adapter.
    feeds = [i for i, (cls, url) in enumerate(order)
             if cls in ("RssAdapter", "FxTwitterAdapter", "TikTokAdapter",
                        "InstaloaderAdapter", "FacebookAdapter")]
    assert feeds, f"no feed adapters built: {names}"
    assert max(stories) < min(feeds), f"stories not first: {names}"
    # Comments stay after the feeds (they read this pass's store).
    comments = [i for i, (cls, _) in enumerate(order)
                if cls in ("YoutubeCommentsAdapter",
                           "TikTokCommentsAdapter")]
    assert comments, f"no comments adapters built: {names}"
    assert min(comments) > max(feeds), f"comments not last: {names}"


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
