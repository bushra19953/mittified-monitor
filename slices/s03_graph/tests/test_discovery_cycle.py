"""Integration tests — tasks 24 and 35 proven through a real SweepRunner pass.

The sweep (s02) is the live cycle: the discovery cycle runs on the pass's
accepted packets (task 24) and a spike mid-pass re-prioritises the surfaces
still to poll (task 35). All fixtures are invented; no network, no real
handles. Runs on scratch tmp dirs only.
"""

import json
import os

from mittified_monitor.core.models import GraphNode, to_dict
from mittified_monitor.core.store import JsonlStore
from s02_sweep.sweep import RecordedSampleAdapter, SweepRunner

NOW = "2026-12-06T08:00:00+00:00"


def _packet(packet_id, handle, platform, text, metrics=None):
    return {
        "packet_id": packet_id,
        "source_url": f"https://example.invalid/{packet_id}",
        "captured_at": NOW,
        "creator_handle": handle,
        "platform": platform,
        "kind": "post",
        "text": text,
        "metrics": metrics or {},
        "raw_path": "",
        "blocked_reason": "",
    }


def _write_fixture(path, packets):
    with open(path, "w", encoding="utf-8") as f:
        for pkt in packets:
            f.write(json.dumps(pkt) + "\n")


def _seed_graph_state(base, nodes):
    JsonlStore("graph_state", base=base).append({
        "type": "snapshot",
        "at": NOW,
        "nodes": [to_dict(n) for n in nodes],
        "edges": [],
    })


def test_sweep_run_honours_40_percent_reservation(tmp_path):
    base = str(tmp_path)
    fixture = os.path.join(base, "fixture.jsonl")
    packets = []
    for i in range(6):
        nxt = (i + 1) % 6
        packets.append(_packet(
            f"p{i}", f"@stale_{i}", "youtube",
            f"Shoutout to @stale_{nxt} and @rising_star",
            {"subscribers": 5_000_000}))
    packets.append(_packet(
        "p6", "@rising_star", "youtube",
        "Thanks @stale_0 for the feature", {"subscribers": 50_000}))
    _write_fixture(fixture, packets)
    runner = SweepRunner(base=base)
    report = runner.run([RecordedSampleAdapter("youtube", fixture)], now=NOW)
    assert report.total_packets == 7
    # 10 slots -> 4 reserved / 6 core. Core got exactly 6; the 3 unspent
    # reserved slots were NOT handed to the stale loop.
    assert report.discovery_core == 6
    assert report.discovery_rising == 1
    assert report.discovery_reserved_unused == 3
    assert "reserved_unused=3" in report.discovery_status
    rows = JsonlStore("discovery_candidates", base=base).read_all()
    assert len(rows) == 7
    assert [r["name"] for r in rows if r["slot"] == "rising"] == ["@rising_star"]
    assert sum(1 for r in rows if r["slot"] == "core") == 6


def test_sweep_spike_on_x_finds_linked_surfaces_already_polled(tmp_path):
    base = str(tmp_path)
    _seed_graph_state(base, [GraphNode(
        node_id="multi_fixture", canonical_name="multi_fixture",
        aliases={"x": "multi_fixture", "youtube": "multi_fixture",
                 "instagram": "multi_fixture"},
        subscribers=120_000, state="active")])
    fixture = os.path.join(base, "fixture.jsonl")
    _write_fixture(fixture, [
        # Spike on X: 300k views vs a 50k baseline = 6x the flash bar (3x).
        _packet("x1", "multi_fixture", "x", "New clip out now",
                {"views": 300_000, "baseline_median_views": 50_000}),
        _packet("fb1", "fb_fixture", "facebook", "Hello", {}),
        _packet("tt1", "tt_fixture", "tiktok", "Hello", {}),
        _packet("yt1", "multi_fixture", "youtube", "New video", {}),
        _packet("ig1", "multi_fixture", "instagram", "New reel", {}),
    ])
    runner = SweepRunner(base=base)
    adapters = [RecordedSampleAdapter(s, fixture) for s in
                ("x", "facebook", "tiktok", "youtube", "instagram")]
    report = runner.run(adapters, now=NOW)
    # Priority order (Bushra, 2026-12-09) polls YouTube and Instagram
    # BEFORE X, so when the X spike lands its linked surfaces have
    # already run — there is nothing left to pull forward, and no
    # reprioritisation is recorded. The spike mechanism itself is
    # unchanged; it now only reorders the not-yet-polled tail.
    assert [o.surface for o in report.outcomes] == [
        "youtube", "instagram", "tiktok", "x", "facebook"]
    assert report.spike_reprioritisations == []


def test_sweep_spike_on_tiktok_reprioritises_pending_linked_surfaces(
        tmp_path):
    base = str(tmp_path)
    _seed_graph_state(base, [GraphNode(
        node_id="multi_fixture", canonical_name="multi_fixture",
        aliases={"tiktok": "multi_fixture",
                 "facebook": "multi_fixture",
                 "youtube": "multi_fixture",
                 "instagram": "multi_fixture"},
        subscribers=120_000, state="active")])
    fixture = os.path.join(base, "fixture.jsonl")
    _write_fixture(fixture, [
        # Spike on TikTok: 300k views vs a 50k baseline.
        _packet("tt1", "multi_fixture", "tiktok", "New clip out now",
                {"views": 300_000, "baseline_median_views": 50_000}),
        _packet("fb1", "multi_fixture", "facebook", "Hello", {}),
        _packet("x1", "x_fixture", "x", "Hello", {}),
        _packet("yt1", "multi_fixture", "youtube", "New video", {}),
        _packet("ig1", "multi_fixture", "instagram", "New reel", {}),
    ])
    runner = SweepRunner(base=base)
    adapters = [RecordedSampleAdapter(s, fixture) for s in
                ("x", "facebook", "tiktok", "youtube", "instagram")]
    report = runner.run(adapters, now=NOW)
    # Priority order polls YouTube/Instagram first; the TikTok spike
    # then pulls its still-pending linked surface (facebook) ahead of
    # the unlinked X for the rest of the pass.
    assert [o.surface for o in report.outcomes] == [
        "youtube", "instagram", "tiktok", "facebook", "x"]
    assert len(report.spike_reprioritisations) == 1
    entry = report.spike_reprioritisations[0]
    assert entry["surface"] == "tiktok"
    assert entry["handle"] == "multi_fixture"
    assert entry["fan_out"] == ["tiktok", "facebook", "instagram",
                                "youtube"]
    assert entry["new_order"] == ["facebook", "x"]


def test_sweep_no_spike_keeps_configured_order(tmp_path):
    base = str(tmp_path)
    fixture = os.path.join(base, "fixture.jsonl")
    _write_fixture(fixture, [
        _packet("x1", "plain_fixture", "x", "Hello",
                {"views": 100, "baseline_median_views": 50_000}),
        _packet("fb1", "fb_fixture", "facebook", "Hello", {}),
    ])
    runner = SweepRunner(base=base)
    report = runner.run([RecordedSampleAdapter(s, fixture)
                         for s in ("x", "facebook")], now=NOW)
    assert [o.surface for o in report.outcomes] == ["x", "facebook"]
    assert report.spike_reprioritisations == []
