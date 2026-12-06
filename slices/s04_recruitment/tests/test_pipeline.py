"""Tests for the pipeline — tasks 31-40 wired together."""

import os
import sys

# daily_maintenance(config_path=...) publishes via the s02 config file
# API at runtime; the slices dir must be importable.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from fixtures import NOW, daily_sets, edge, node, ts, verified_lead
from recruitment.models import (
    CollisionEvent,
    MultiPlatformSpike,
    RecruitmentCandidate,
    Shock,
)
from recruitment.pipeline import RecruitmentEngine


def test_process_verified_lead_recruits_and_buds(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    nodes = {
        "fixture_editor": node("fixture_editor", "Fixture Editor"),
        "fixture_buddy": node("fixture_buddy", "Fixture Buddy"),
    }
    engine.register_nodes(list(nodes.values()))
    edges = [edge("fixture_editor", "fixture_buddy", 2.0)]
    lead = verified_lead(entities=["fixture_guest"])
    cands = engine.process_verified_lead(
        lead,
        tagged_people=[{"handle": "fixture_editor", "role": "editor"}],
        edges=edges,
        nodes_by_id=nodes,
        now=ts(0),
    )
    # tagged editor (known node -> NOT re-recruited), mentioned guest recruited,
    # plus second-degree bud of the guest is none (no edges from guest).
    handles = [c.handle for c in cands]
    assert "fixture_guest" in handles
    assert "fixture_editor" not in handles  # already a known node


def test_process_verified_lead_blocked_when_unverified(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    lead = verified_lead()
    lead.status = "killed"
    assert engine.process_verified_lead(lead, [{"handle": "x", "role": "editor"}]) == []


def test_process_collision_delegates(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    big = node("big_01", "Big Fixture", subscribers=400_000, state="active")
    cand = engine.process_collision(
        CollisionEvent("fixture_small", "big_01", "callout"), [big]
    )
    assert cand is not None and cand.priority == "urgent"


def test_fan_out_spike_uses_alias_index(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    engine.register_nodes([
        node("n1", "Fixture Alpha", aliases={"youtube": "a", "x": "a", "instagram": "a"})
    ])
    assert engine.fan_out_spike("n1", "x") == ["x", "instagram", "youtube"]


def test_flop_check_round_trip(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    engine.record_flop_for("n1", flop_lead_id="lead-9", flop_at=ts(10))
    assert engine.flop_check("n1", now=NOW)[0] is True  # never checked: due
    spike = MultiPlatformSpike(
        node_id="n1", surfaces=["youtube", "x"], verified=True
    )
    assert engine.flop_check("n1", spike=spike, now=NOW) == (
        True,
        "verified_multi_platform_spike",
    )
    assert engine.flop_check("fixture_ghost", now=NOW) == (True, "not_on_flop_cooldown")


def test_daily_maintenance_wires_health_decay_loops_regional(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    engine.record_loop_for(("n1", "n2"), ts(0))
    engine.record_loop_for(("n1", "n2"), ts(0))  # recycled: count 2
    nodes = [
        node("n1", state="active", last_seen_days_ago=9),  # decays
        node("n2", state="active", last_seen_days_ago=1),  # stays
    ]
    risers = [
        RecruitmentCandidate(
            candidate_id="cand-r1", handle="r1", source="regional",
            niche="gaming", region="PK", velocity=4.0,
        ),
        RecruitmentCandidate(
            candidate_id="cand-r2", handle="r2", source="regional",
            niche="gaming", region="PK", velocity=1.0,  # below threshold
        ),
    ]
    run = engine.daily_maintenance(
        daily_sets(days=7, shared=12),
        ["drama"],
        nodes,
        activity={},
        risers=risers,
        shocks=[],
        now=NOW,
    )
    assert run.health is not None and run.health.dominated is True
    assert run.decayed == [("n1", "active", "demoted")]
    assert len(run.downranked_loops) == 1
    assert run.downranked_loops[0].rank_multiplier == 0.5
    assert [c.handle for c in run.surfaced_regional] == ["r1"]
    assert any("dominated" in note for note in run.notes)


def test_daily_maintenance_shock_mutation_restores_loop(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    engine.record_loop_for(("n1", "n2"), ts(0))
    engine.record_loop_for(("n1", "n2"), ts(0))
    shock = Shock(kind="fir", entity_ids=["n1"], detected_at=ts(1))
    run = engine.daily_maintenance([], ["drama"], [], {}, shocks=[shock], now=NOW)
    assert run.downranked_loops == []
    loop = engine.loops[frozenset(("n1", "n2"))]
    assert loop.status == "mutated"
    assert loop.rank_multiplier == 1.0


def test_save_and_load_candidates_round_trip(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    cands = [
        RecruitmentCandidate(candidate_id="cand-a", handle="a", source="collision"),
        RecruitmentCandidate(candidate_id="cand-b", handle="b", source="verified_lead"),
    ]
    assert engine.save_candidates(cands) == 2
    rows = engine.load_candidates()
    assert [r["handle"] for r in rows] == ["a", "b"]
    assert rows[0]["source"] == "collision"
    # append-only: a second save adds rows, never rewrites
    engine.save_candidates(cands[:1])
    assert len(engine.load_candidates()) == 3


# --- task 31: dominated window publishes widened terms to the sweep config ---

def test_daily_maintenance_publishes_widened_terms(tmp_path):
    from s02_sweep.config import load_config

    engine = RecruitmentEngine(store_base=str(tmp_path))
    cfg_path = str(tmp_path / "config.ini")
    run = engine.daily_maintenance(
        daily_sets(days=7, shared=12), ["drama"], [], {},
        now=NOW, config_path=cfg_path)
    assert run.health.dominated is True
    assert "diss track" in run.health.widened_terms
    assert "diss track" in load_config(cfg_path).get("search", "terms")
    assert any("published to config" in note for note in run.notes)


def test_daily_maintenance_healthy_window_publishes_nothing(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    cfg_path = str(tmp_path / "config.ini")
    fresh = [{f"fixture_day{d}_{i}" for i in range(20)} for d in range(7)]
    run = engine.daily_maintenance(
        fresh, ["drama"], [], {}, now=NOW, config_path=cfg_path)
    assert run.health.dominated is False
    assert not os.path.exists(cfg_path)


# --- task 36: yield decay inside daily maintenance ---------------------------

def test_daily_maintenance_decays_low_yield_poster(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    nodes = [node("n1", state="active", last_seen_days_ago=0)]
    history = [2000] * 13 + [100] * 7  # posts daily, all recent below median
    run = engine.daily_maintenance(
        [], ["drama"], nodes, activity={"n1": ts(0)},
        now=NOW, view_histories={"n1": history})
    assert ("n1", "active", "demoted") in run.decayed


# --- task 32: recruit from the gates stage's admitted leads -------------------

def test_recruit_admitted_leads_reads_leads_jsonl(tmp_path):
    from mittified_monitor.core.models import Lead, to_dict
    from mittified_monitor.core.store import JsonlStore

    base = str(tmp_path)
    JsonlStore("leads", base=base).append(to_dict(Lead(
        lead_id="lead-1", title="Fixture story",
        entities=["fixture_guest"], platforms=["youtube", "instagram"],
        earliest_receipt_at=ts(0),
        earliest_receipt_url="https://example.invalid/receipt/1",
        status="new", created_at=ts(0))))
    JsonlStore("leads", base=base).append(to_dict(Lead(
        lead_id="lead-2", title="Quarantined story",
        entities=["fixture_other"], platforms=["youtube"],
        earliest_receipt_at=ts(0),
        earliest_receipt_url="https://example.invalid/receipt/2",
        status="quarantined", blocked_reason="no_primary_receipt_quarantine",
        created_at=ts(0))))
    engine = RecruitmentEngine(store_base=base)
    report = engine.recruit_admitted_leads(base=base, now=ts(0))
    assert report["leads_read"] == 2
    assert report["admitted"] == 1
    assert report["recruited"] == 1
    assert report["handles"] == ["fixture_guest"]
    assert [r["handle"] for r in engine.load_candidates()] == ["fixture_guest"]


# --- tasks 33 + 38: collision ingest + live-clash riser ranking --------------

def test_ingest_packet_recruits_urgent_collision_candidate(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    big = node("big_01", "Big Fixture", subscribers=500_000, state="active",
               baseline=200_000)
    packet = {
        "packet_id": "pkt-callout-1",
        "source_url": "https://example.invalid/v1",
        "captured_at": ts(0),
        "creator_handle": "small_fixture",
        "platform": "youtube",
        "kind": "post",
        "text": "CALLOUT: @big_01 you cannot hide this",
        "metrics": {"views": 120_000},
        "blocked_reason": "",
    }
    result = engine.ingest_packet(packet, [big], now=ts(0))
    assert result["collision"] is True
    assert result["candidate"] is not None
    assert result["candidate"].priority == "urgent"
    assert result["candidate"].handle == "small_fixture"
    # The clash was ranked too: 120k/15k... small has 0 known subs here,
    # so surge = views alone (120k) vs big at baseline 200k/500k = 0.4.
    ranked = result["ranked_risers"]
    assert ranked[0]["handle"] == "small_fixture"
    assert ranked[0]["rank"] == 1
    assert ranked[0]["surge_ratio"] == 120_000.0
    assert ranked[1]["handle"] == "big_01"
    rows = engine.load_candidates()
    assert any(r["handle"] == "small_fixture" and r["priority"] == "urgent"
               for r in rows)


def test_ingest_packet_without_collision_recruits_nothing(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    packet = {
        "packet_id": "pkt-plain-1",
        "source_url": "https://example.invalid/v1",
        "captured_at": ts(0),
        "creator_handle": "plain_fixture",
        "platform": "youtube",
        "kind": "post",
        "text": "Great chat with @big_01 today",
        "metrics": {},
        "blocked_reason": "",
    }
    result = engine.ingest_packet(packet, [], now=ts(0))
    assert result == {"collision": False, "candidate": None,
                      "ranked_risers": [], "recruited_risers": []}
    assert engine.load_candidates() == []


def test_handle_live_clash_ranks_rising_creator_first(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    nodes = [
        node("rising_01", "Rising Fixture", subscribers=15_000, baseline=2_000),
        node("big_01", "Big Fixture", subscribers=500_000, state="active",
             baseline=200_000),
    ]
    event = CollisionEvent("rising_01", "big_01", "callout",
                           evidence_url="https://example.invalid/v1")
    result = engine.handle_live_clash(
        event, nodes,
        views_by_handle={"rising_01": 120_000, "big_01": 300_000}, now=ts(0))
    ranked = result["ranked_risers"]
    # 15k subs / 120k views -> surge 8.0, rank 1; stale mega 0.6, rank 2.
    assert [(r["handle"], r["rank"]) for r in ranked] == [
        ("rising_01", 1), ("big_01", 2)]
    assert ranked[0]["surge_ratio"] == 8.0
    assert ranked[1]["surge_ratio"] == 0.6
    assert [c.handle for c in result["recruited_risers"]] == ["rising_01"]
    assert result["candidate"] is not None
    assert result["candidate"].priority == "urgent"


def test_spike_reprioritise_moves_linked_surfaces_first(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    engine.register_nodes([
        node("n1", "Fixture Alpha",
             aliases={"youtube": "a", "x": "a", "instagram": "a"})])
    assert engine.spike_reprioritise(
        "n1", "x", ["facebook", "tiktok", "youtube", "instagram"]) == [
            "instagram", "youtube", "facebook", "tiktok"]
    # Unknown node: order untouched.
    assert engine.spike_reprioritise(
        "ghost", "x", ["youtube", "instagram"]) == ["youtube", "instagram"]
