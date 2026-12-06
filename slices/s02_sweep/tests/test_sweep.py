"""Task 13 tests — bounded sweep runner. Fixture adapters only."""

import json
import os

from mittified_monitor.core.models import AssetPacket
from sweep import RecordedSampleAdapter, SweepRunner

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")
NOW = "2026-12-01T08:00:00+00:00"


def _fixture_path():
    return os.path.join(FIXTURES, "sample_packets.jsonl")


def _read_jsonl(base, name):
    path = os.path.join(base, f"{name}.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class FailingAdapter:
    surface = "facebook"

    def poll(self, ctx):
        raise RuntimeError("simulated surface outage")


def test_bounded_pass_accepts_tagged_and_blocks_untagged(tmp_path):
    runner = SweepRunner(base=str(tmp_path))
    adapters = [
        RecordedSampleAdapter("youtube", _fixture_path()),
        RecordedSampleAdapter("instagram", _fixture_path()),
        RecordedSampleAdapter("x", _fixture_path()),
    ]
    report = runner.run(adapters, now=NOW)
    # 3 good packets accepted; the no-attribution x packet is blocked.
    assert report.total_packets == 3
    assert report.blocked == 1
    assert report.failed_surfaces == []
    assert [o.surface for o in report.outcomes] == ["youtube", "instagram", "x"]
    assert all(o.status == "ok" for o in report.outcomes)

    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 3
    assert all(p["source_url"] and p["creator_handle"] for p in stored)
    blocked = _read_jsonl(str(tmp_path), "blocked")
    assert len(blocked) == 1
    assert blocked[0]["packet_id"] == "pkt-noattr-001"
    assert "missing_attribution" in blocked[0]["blocked_reason"]

    snapshots = os.listdir(os.path.join(str(tmp_path), "snapshots"))
    assert len(snapshots) == 3  # one snapshot per accepted packet


def test_one_surface_failure_never_stalls_the_rest(tmp_path):
    runner = SweepRunner(base=str(tmp_path))
    adapters = [
        RecordedSampleAdapter("youtube", _fixture_path()),
        FailingAdapter(),
        RecordedSampleAdapter("x", _fixture_path()),
    ]
    report = runner.run(adapters, now=NOW)
    assert report.failed_surfaces == ["facebook"]
    assert report.total_packets == 2  # youtube 1 + x 1 (noattr blocked)
    assert report.blocked == 1


def test_total_item_budget_is_honoured(tmp_path):
    runner = SweepRunner(base=str(tmp_path), max_items_total=1)
    adapters = [
        RecordedSampleAdapter("youtube", _fixture_path()),
        RecordedSampleAdapter("instagram", _fixture_path()),
    ]
    report = runner.run(adapters, now=NOW)
    assert report.total_packets == 1
    assert report.outcomes[1].status == "skipped"
    assert "budget" in report.outcomes[1].reason


def test_per_surface_item_cap(tmp_path):
    runner = SweepRunner(base=str(tmp_path), max_items_per_surface=1)
    adapters = [RecordedSampleAdapter("x", _fixture_path())]
    report = runner.run(adapters, now=NOW)
    # x fixture has 2 packets (1 good + 1 unattributed); cap 1 takes the good one.
    assert report.total_packets == 1
    assert report.blocked == 0


def test_unknown_surface_is_skipped(tmp_path):
    class MysteryAdapter:
        surface = "myspace"

        def poll(self, ctx):
            return []

    runner = SweepRunner(base=str(tmp_path))
    report = runner.run([MysteryAdapter()], now=NOW)
    assert report.outcomes[0].status == "skipped"
    assert report.total_packets == 0


def test_repeat_pass_writes_zero_new_rows(tmp_path):
    # Defect 1 (tasks 13/18): a second sweep over the same fixture must
    # not re-store the same packet_id. Two separate runner instances,
    # mirroring two CLI invocations.
    adapters = [RecordedSampleAdapter("youtube", _fixture_path())]
    first = SweepRunner(base=str(tmp_path)).run(adapters, now=NOW)
    assert first.total_packets == 1
    assert first.duplicates == 0
    second = SweepRunner(base=str(tmp_path)).run(adapters, now=NOW)
    assert second.total_packets == 0
    assert second.duplicates == 1
    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 1
    assert stored[0]["packet_id"] == "pkt-alpha-001"


def test_duplicate_surface_adapter_runs_once(tmp_path):
    runner = SweepRunner(base=str(tmp_path))
    adapters = [
        RecordedSampleAdapter("youtube", _fixture_path()),
        RecordedSampleAdapter("youtube", _fixture_path()),
    ]
    report = runner.run(adapters, now=NOW)
    assert len(report.outcomes) == 1
    assert report.total_packets == 1


def test_two_feeds_same_surface_both_run(tmp_path):
    """Two different feeds on one surface (e.g. two YouTube channels)
    must both be polled — the per-surface guard is per source, not per
    surface name. Proven live: the Khabri 2.0 feed was silently skipped
    while Mittified's ran."""
    from rss import RssAdapter

    with open(os.path.join(FIXTURES, "sample_rss.xml"), "rb") as f:
        alpha = f.read()
    beta = alpha.replace(b"alpha100", b"beta100").replace(
        b"alpha101", b"beta101").replace(
        b"Creator Alpha", b"Creator Beta").replace(
        b"creator_alpha", b"creator_beta")
    adapters = [
        RssAdapter("https://www.example.com/feed/alpha", surface="youtube",
                   opener=lambda url: alpha, sleep=lambda s: None,
                   min_interval_s=0),
        RssAdapter("https://www.example.com/feed/beta", surface="youtube",
                   opener=lambda url: beta, sleep=lambda s: None,
                   min_interval_s=0),
    ]
    report = SweepRunner(base=str(tmp_path)).run(adapters, now=NOW)
    assert len(report.outcomes) == 2
    assert report.total_packets == 4
    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 4
    assert {r["creator_handle"] for r in stored} == {
        "creator_alpha", "creator_beta"}
