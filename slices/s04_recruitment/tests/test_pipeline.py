"""Tests for the pipeline — tasks 31-40 wired together."""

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
