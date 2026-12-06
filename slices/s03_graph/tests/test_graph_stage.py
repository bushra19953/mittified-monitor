"""Tests for run_graph_stage() — the pipeline stage that builds the living
graph from captured packets (packets.jsonl -> graph_state snapshot).

All handles are invented fixtures; no network, no real data.
"""

import json
import os

from mittified_monitor.core.models import AssetPacket, to_dict, utcnow
from mittified_monitor.core.store import JsonlStore
from s03_graph.graph import LivingGraph, run_graph_stage

T0 = "2026-12-06T00:00:00+00:00"


def _packet(packet_id, handle, text="", platform="youtube", at=T0, **kw):
    pkt = AssetPacket(packet_id=packet_id, source_url=f"https://example.invalid/{packet_id}",
                      captured_at=at, creator_handle=handle, platform=platform,
                      kind="post", text=text, **kw)
    return to_dict(pkt)


def _write_packets(base, packets):
    store = JsonlStore("packets", base=base)
    for pkt in packets:
        store.append(pkt)


def test_stage_builds_one_node_per_creator(tmp_path):
    base = str(tmp_path)
    _write_packets(base, [
        _packet("p1", "alpha_fixture", text="First video"),
        _packet("p2", "alpha_fixture", text="Second video"),
        _packet("p3", "beta_fixture", text="Hello world"),
    ])
    report = run_graph_stage(base=base)
    assert report["packets_read"] == 3
    assert report["packets_processed"] == 3
    assert report["nodes"] == 2
    assert report["edges"] == 0
    graph = LivingGraph.load(base=base)
    # Packet nodes are keyed by canonical (normalized) id; aliases keep
    # the raw spelling as seen on the platform.
    assert graph.nodes["alphafixture"].canonical_name == "alpha_fixture"
    assert graph.nodes["alphafixture"].aliases == {"youtube": "alpha_fixture"}
    assert graph.nodes["betafixture"].canonical_name == "beta_fixture"


def test_stage_bumps_edges_from_mentions_and_credits(tmp_path):
    base = str(tmp_path)
    now = utcnow()  # current time: the tick's decay over seconds is ~nil
    _write_packets(base, [
        _packet("p1", "alpha_fixture",
                text="Great chat with @beta_fixture today", at=now),
        _packet("p2", "beta_fixture",
                text="New episode ft. Gamma Fixture", at=now),
    ])
    report = run_graph_stage(base=base)
    assert report["mentions_found"] == 2
    assert report["edges_bumped"] == 2
    # Co-mentions are symmetric: 2 bumps -> 4 directed edges.
    assert report["edges"] == 4
    graph = LivingGraph.load(base=base)
    assert graph.edges[("alphafixture", "@beta_fixture")].weight == 1.0
    assert graph.edges[("@beta_fixture", "alphafixture")].weight == 1.0
    assert "Gamma Fixture" in graph.nodes
    assert graph.nodes["Gamma Fixture"].canonical_name == "Gamma Fixture"


def test_stage_skips_self_mentions_and_empty_handles(tmp_path):
    base = str(tmp_path)
    _write_packets(base, [
        _packet("p1", "alpha_fixture", text="Follow @alpha_fixture!"),
        _packet("p2", "", text="No creator here"),
    ])
    report = run_graph_stage(base=base)
    assert report["packets_read"] == 2
    assert report["packets_processed"] == 1
    assert report["packets_skipped"] == 1
    assert report["nodes"] == 1
    assert report["edges"] == 0


def test_stage_rerun_is_idempotent(tmp_path):
    base = str(tmp_path)
    now = utcnow()  # current time: the tick's decay over seconds is ~nil
    _write_packets(base, [
        _packet("p1", "alpha_fixture", text="Shoutout to @beta_fixture", at=now),
        _packet("p2", "beta_fixture", text="Replying to @alpha_fixture", at=now),
    ])
    first = run_graph_stage(base=base)
    assert first["nodes"] == 4  # alpha, beta, @beta_fixture, @alpha_fixture
    assert first["edges"] == 4
    second = run_graph_stage(base=base)
    assert second["packets_read"] == 2
    assert second["packets_processed"] == 0  # nothing new to apply
    assert second["nodes"] == first["nodes"]
    assert second["edges"] == first["edges"]
    graph = LivingGraph.load(base=base)
    assert graph.edges[("alphafixture", "@beta_fixture")].weight == 1.0
    assert graph.edges[("betafixture", "@alpha_fixture")].weight == 1.0


def test_stage_loads_existing_graph_and_adds_new_packets(tmp_path):
    base = str(tmp_path)
    _write_packets(base, [_packet("p1", "alpha_fixture", text="One")])
    run_graph_stage(base=base)
    _write_packets(base, [_packet("p2", "gamma_fixture", text="Two")])
    report = run_graph_stage(base=base)
    assert report["packets_processed"] == 1  # only the new packet
    assert report["nodes"] == 2
    graph = LivingGraph.load(base=base)
    assert "alphafixture" in graph.nodes and "gammafixture" in graph.nodes


def test_stage_empty_store_reports_zeros(tmp_path):
    report = run_graph_stage(base=str(tmp_path))
    assert report == {
        "packets_read": 0, "packets_processed": 0, "packets_skipped": 0,
        "nodes": 0, "edges": 0, "active_nodes": 0, "mentions_found": 0,
        "edges_bumped": 0, "packets_enriched": 0, "entities_found": 0,
        "identities_resolved": 0, "nodes_merged": 0, "edges_remapped": 0,
        "identity_evidence": 0,
        "curated_aliases": report["curated_aliases"],
        "tick": report["tick"],
    }
    assert report["tick"]["edges_left"] == 0


def test_stage_no_velocity_signal_leaves_nodes_cold(tmp_path):
    # Packets carry no view counts, so the tick gets no breakout scores
    # and no node earns an active slot — the graph's designed behaviour.
    base = str(tmp_path)
    _write_packets(base, [_packet("p1", "alpha_fixture", text="One")])
    report = run_graph_stage(base=base)
    assert report["active_nodes"] == 0
    assert LivingGraph.load(base=base).nodes["alphafixture"].state == "cold"


def test_stage_reads_description_from_metrics(tmp_path):
    base = str(tmp_path)
    _write_packets(base, [
        _packet("p1", "alpha_fixture", text="Title only",
                metrics={"description": "Thanks to @beta_fixture for the help"}),
    ])
    report = run_graph_stage(base=base)
    assert report["mentions_found"] == 1
    assert report["edges"] == 2
