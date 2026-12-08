"""BLOCKER 2 tests — podcast intake cap in the sweep runner.

The live store is ~55% podcasts while the real corpus is <2%
podcasts: 3 podcast RSS feeds x the per-surface cap could flood a
sweep with up to 600 episodes. The runner enforces a hard per-sweep
podcast budget (default 5, shared across all podcast feeds in the
pass) so social/news packets dominate intake. Fixture adapters only;
scratch tmp_path dirs, never data_live.
"""

import configparser
import json
import os
from datetime import datetime, timedelta, timezone

from mittified_monitor.core.models import AssetPacket
from sweep import DEFAULT_PODCAST_MAX_PER_SWEEP, SweepRunner

# Frozen per-run, not per-calendar: the attention window is 7 days
# from WALL-CLOCK (s05 shift_attention uses datetime.now), so a fixed
# 2026-12-01 NOW drifted out of the window on 2026-12-08 — the
# first-break ledger entries aged out, the map lost its "podcasts"
# entry (podcasts is not in SURFACES), the repeat-pass cap collapsed
# to 1, and the test failed on the clean baseline too. Keep the
# fixture 1 day old so it stays in-window forever.
NOW = (datetime.now(timezone.utc) - timedelta(days=1)).replace(
    microsecond=0).isoformat()


def _read_jsonl(base, name):
    path = os.path.join(base, f"{name}.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class FloodAdapter:
    """Returns ``count`` fully-attributed packets for one surface."""

    def __init__(self, surface, count, kind="post", prefix="pkt",
                 feed_url=None):
        self.surface = surface
        self.count = count
        self.kind = kind
        self.prefix = prefix
        # Distinct feed_url per adapter: the runner dedupes on
        # (surface, source), so three feeds on one surface need three
        # sources to all run — exactly like the three podcast RSS URLs.
        self.feed_url = feed_url

    def poll(self, ctx):
        return [
            AssetPacket(
                packet_id=f"{self.prefix}-{self.surface}-{i:03d}",
                source_url=f"https://example.com/{self.surface}/{i}",
                captured_at=NOW,
                creator_handle=f"{self.surface}-show-{i}",
                platform=self.surface,
                kind=self.kind,
                text=f"{self.surface} item {i} about the story",
            )
            for i in range(self.count)
        ]


def _surface_counts(base):
    counts = {}
    for row in _read_jsonl(base, "packets"):
        counts[row["platform"]] = counts.get(row["platform"], 0) + 1
    return counts


def test_default_cap_is_five(tmp_path):
    runner = SweepRunner(base=str(tmp_path))
    assert runner.podcast_max_items_per_sweep == 5
    assert DEFAULT_PODCAST_MAX_PER_SWEEP == 5


def test_podcast_flood_capped_and_social_news_dominate(tmp_path):
    """Before: 40 podcast episodes offered vs 50 social/news packets.
    After: 5 podcasts stored, 50 social/news stored — podcasts 9% of
    intake, social/news dominate."""
    runner = SweepRunner(base=str(tmp_path))
    report = runner.run([
        FloodAdapter("podcasts", 40, kind="podcast", prefix="ep"),
        FloodAdapter("news", 30),
        FloodAdapter("youtube", 20),
    ], now=NOW)
    counts = _surface_counts(str(tmp_path))
    assert counts["podcasts"] == 5
    assert counts["news"] == 30
    assert counts["youtube"] == 20
    assert report.podcast_packets == 5
    assert report.podcast_cap == 5
    assert report.podcast_dropped_by_cap == 35  # 40 offered - 5 kept
    assert report.total_packets == 55
    social_news = counts["news"] + counts["youtube"]
    assert social_news >= 10 * counts["podcasts"]
    # The 5 kept episodes are the first 5 offered (stable order).
    kept = [r["packet_id"] for r in _read_jsonl(str(tmp_path), "packets")
            if r["platform"] == "podcasts"]
    assert kept == [f"ep-podcasts-{i:03d}" for i in range(5)]


def test_cap_is_shared_across_all_podcast_feeds(tmp_path):
    """Three podcast RSS feeds (the live config's three) each offering
    10 episodes still land only 5 total — the cap binds the surface,
    not one adapter."""
    runner = SweepRunner(base=str(tmp_path))
    report = runner.run([
        FloodAdapter("podcasts", 10, kind="podcast", prefix="feed-a",
                     feed_url="https://example.com/feed-a.xml"),
        FloodAdapter("podcasts", 10, kind="podcast", prefix="feed-b",
                     feed_url="https://example.com/feed-b.xml"),
        FloodAdapter("podcasts", 10, kind="podcast", prefix="feed-c",
                     feed_url="https://example.com/feed-c.xml"),
        FloodAdapter("news", 10),
    ], now=NOW)
    counts = _surface_counts(str(tmp_path))
    assert counts["podcasts"] == 5
    assert counts["news"] == 10
    assert report.podcast_packets == 5
    assert report.podcast_dropped_by_cap == 25  # 30 offered - 5 kept


def test_cap_does_not_starve_other_surfaces(tmp_path):
    """A podcast flood must not eat the total budget or other surfaces'
    caps: news/x/facebook still land in full."""
    runner = SweepRunner(base=str(tmp_path), max_items_total=200)
    report = runner.run([
        FloodAdapter("podcasts", 100, kind="podcast"),
        FloodAdapter("news", 25),
        FloodAdapter("x", 25),
        FloodAdapter("facebook", 25),
    ], now=NOW)
    counts = _surface_counts(str(tmp_path))
    assert counts == {"podcasts": 5, "news": 25, "x": 25, "facebook": 25}
    assert report.total_packets == 80


def test_config_overrides_default_cap(tmp_path):
    cfg = configparser.ConfigParser()
    cfg.read_string("[sweep]\npodcast_max_items_per_sweep = 2\n")
    runner = SweepRunner(base=str(tmp_path), config=cfg)
    assert runner.podcast_max_items_per_sweep == 2
    report = runner.run([FloodAdapter("podcasts", 10, kind="podcast")],
                        now=NOW)
    assert report.podcast_packets == 2
    assert report.podcast_dropped_by_cap == 8


def test_constructor_arg_beats_config(tmp_path):
    cfg = configparser.ConfigParser()
    cfg.read_string("[sweep]\npodcast_max_items_per_sweep = 2\n")
    runner = SweepRunner(base=str(tmp_path), config=cfg,
                         podcast_max_items_per_sweep=7)
    assert runner.podcast_max_items_per_sweep == 7
    report = runner.run([FloodAdapter("podcasts", 10, kind="podcast")],
                        now=NOW)
    assert report.podcast_packets == 7


def test_config_file_on_disk_is_picked_up(tmp_path):
    """Production passes no config object, so the runner must read
    <base>/config.ini itself (the __main__ path)."""
    with open(os.path.join(str(tmp_path), "config.ini"),
              "w", encoding="utf-8") as f:
        f.write("[sweep]\npodcast_max_items_per_sweep = 3\n")
    runner = SweepRunner(base=str(tmp_path))
    assert runner.podcast_max_items_per_sweep == 3
    report = runner.run([FloodAdapter("podcasts", 10, kind="podcast")],
                        now=NOW)
    assert report.podcast_packets == 3


def test_cap_zero_switches_podcasts_off(tmp_path):
    runner = SweepRunner(base=str(tmp_path), podcast_max_items_per_sweep=0)
    report = runner.run([
        FloodAdapter("podcasts", 10, kind="podcast"),
        FloodAdapter("news", 5),
    ], now=NOW)
    counts = _surface_counts(str(tmp_path))
    assert counts == {"news": 5}
    assert report.podcast_packets == 0
    assert report.podcast_dropped_by_cap == 10


def test_cap_survives_repeat_pass_without_recounting(tmp_path):
    """A repeat pass over the same episodes stores nothing new and
    does not double-count the cap: dedupe still applies first."""
    adapters = [FloodAdapter("podcasts", 10, kind="podcast")]
    first = SweepRunner(base=str(tmp_path)).run(adapters, now=NOW)
    assert first.podcast_packets == 5
    second = SweepRunner(base=str(tmp_path)).run(adapters, now=NOW)
    assert second.podcast_packets == 0
    assert second.duplicates == 5  # only the 5 stored ids are re-seen
    assert len(_read_jsonl(str(tmp_path), "packets")) == 5
