"""Tests for graph.py — tasks 21 (living graph + 30-day decay) and 22
(no VIP whitelist; slots earned by velocity or spillover)."""

import pytest
from mittified_monitor.core.models import GraphNode
from s03_graph.graph import LivingGraph

T0 = "2026-12-06T00:00:00+00:00"
T30 = "2027-01-05T00:00:00+00:00"  # T0 + 30 days
T60 = "2027-02-04T00:00:00+00:00"  # T0 + 60 days


def _node(node_id, **kw):
    return GraphNode(node_id=node_id, canonical_name=node_id, **kw)


def _graph_with_pair():
    g = LivingGraph()
    g.add_node(_node("alpha"))
    g.add_node(_node("beta"))
    return g


def test_bump_weights_by_kind():
    g = _graph_with_pair()
    g.bump("alpha", "beta", "co-mention", T0)
    # Co-mention is symmetric: both directions +1.0.
    assert g.edges[("alpha", "beta")].weight == 1.0
    assert g.edges[("beta", "alpha")].weight == 1.0
    g.bump("alpha", "beta", "reply", T0)
    assert g.edges[("alpha", "beta")].weight == 2.5  # 1.0 + 1.5
    assert g.edges[("beta", "alpha")].weight == 1.0  # reply is directional
    g.bump("alpha", "beta", "roast", T0)
    assert g.edges[("alpha", "beta")].weight == 4.5  # +2.0


def test_bump_rejects_unknown_kind_and_unknown_node():
    g = _graph_with_pair()
    with pytest.raises(ValueError):
        g.bump("alpha", "beta", "poke", T0)
    with pytest.raises(KeyError):
        g.bump("alpha", "ghost", "reply", T0)


def test_decay_half_life_30_days_and_no_double_decay():
    g = _graph_with_pair()
    for _ in range(8):
        g.bump("alpha", "beta", "co-mention", T0)  # weight 8.0 both ways
    report = g.decay(T30)
    assert g.edges[("alpha", "beta")].weight == 4.0  # one half-life
    assert report["pruned_edges"] == 0
    g.decay(T30)  # same moment again: no further decay
    assert g.edges[("alpha", "beta")].weight == 4.0
    g.decay(T60)
    assert g.edges[("alpha", "beta")].weight == 2.0  # two half-lives total


def test_decay_prunes_dead_edges_and_fades_nodes():
    g = _graph_with_pair()
    g.bump("alpha", "beta", "co-mention", T0)
    g.nodes["alpha"].state = "active"
    g.nodes["beta"].state = "active"
    report = g.decay("2027-06-06T00:00:00+00:00")  # ~182 days: 0.5**6 * 1.0 < 0.05
    assert report["pruned_edges"] == 2  # both directions
    assert g.nodes["alpha"].state == "cold"
    assert g.nodes["beta"].state == "cold"


def test_active_slot_earned_by_velocity_and_lost_without_it():
    g = LivingGraph()
    g.add_node(_node("rising", state="cold"))
    changed = g.refresh_active_slots(T0, {"rising": 6.0})
    assert g.nodes["rising"].state == "active"
    assert changed["activated"] == ["rising"]
    changed = g.refresh_active_slots(T0, {"rising": 0.1})
    assert g.nodes["rising"].state == "cold"
    assert changed["faded"] == ["rising"]


def test_active_slot_earned_by_spillover():
    g = LivingGraph()
    g.add_node(_node("star", state="active"))
    g.add_node(_node("friend", state="cold"))
    g.bump("star", "friend", "roast", T0)  # weight 2.0, the spillover floor
    g.refresh_active_slots(T0, {"star": 5.0})
    assert g.nodes["friend"].state == "active"


def test_probation_nodes_untouched_by_slot_refresh():
    g = LivingGraph()
    g.add_node(_node("prob", state="probation"))
    g.refresh_active_slots(T0, {})
    assert g.nodes["prob"].state == "probation"


def test_pin_vip_is_refused():
    g = _graph_with_pair()
    with pytest.raises(RuntimeError, match="task 22"):
        g.pin_vip("alpha")


def test_add_node_preserves_live_state_on_reimport():
    g = LivingGraph()
    g.add_node(_node("alpha", state="active", last_seen_at=T0))
    g.add_node(_node("alpha", state="cold"))  # bare re-import
    assert g.nodes["alpha"].state == "active"


def test_save_load_round_trip(tmp_path):
    g = _graph_with_pair()
    g.bump("alpha", "beta", "roast", T0)
    g.nodes["alpha"].state = "active"
    g.save(base=str(tmp_path))
    loaded = LivingGraph.load(base=str(tmp_path))
    assert loaded.edges[("alpha", "beta")].weight == 2.0
    assert loaded.nodes["alpha"].state == "active"


def test_load_empty_store_is_empty_graph(tmp_path):
    assert LivingGraph.load(base=str(tmp_path)).nodes == {}


def test_aliases_recorded():
    g = _graph_with_pair()
    g.add_alias("alpha", "instagram", "@alpha_ig_fixture")
    assert g.nodes["alpha"].aliases == {"instagram": "@alpha_ig_fixture"}
    with pytest.raises(KeyError):
        g.add_alias("ghost", "x", "@ghost")
