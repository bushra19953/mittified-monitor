"""Tests: task 93 decision learning loop. Fixture leads only, no network."""

import json
import os

import pytest

from mittified_monitor.core.models import Lead, TriageDecision
from s10_learning.learning import Weights, lead_features, log_decision
from mittified_monitor.core.store import JsonlStore


def _lead():
    return Lead(lead_id="L1", title="t", entities=["Fixture Alpha"],
                platforms=["youtube", "x"], temperature="outrage", score=10.0)


def _weights(tmp_path):
    return Weights(path=str(tmp_path / "weights.json"))


def test_cover_raises_watch_small_kill_lowers(tmp_path):
    w = _weights(tmp_path)
    lead = _lead()
    w.apply_decision(lead, TriageDecision("d1", "L1", "cover"))
    assert w.get("platform:youtube") == pytest.approx(1.10)
    w.apply_decision(lead, TriageDecision("d2", "L1", "watch"))
    assert w.get("platform:youtube") == pytest.approx(1.10 * 1.02)
    w.apply_decision(lead, TriageDecision("d3", "L1", "kill"))
    assert w.get("platform:youtube") == pytest.approx(1.10 * 1.02 * 0.90)


def test_weights_clamp_at_ceiling_and_floor(tmp_path):
    w = _weights(tmp_path)
    lead = _lead()
    for i in range(30):
        w.apply_decision(lead, TriageDecision(f"c{i}", "L1", "cover"))
    assert w.get("platform:youtube") == pytest.approx(3.0)
    for i in range(60):
        w.apply_decision(lead, TriageDecision(f"k{i}", "L1", "kill"))
    assert w.get("platform:youtube") == pytest.approx(0.10)


def test_weights_persist_and_reload(tmp_path):
    w = _weights(tmp_path)
    w.apply_decision(_lead(), TriageDecision("d1", "L1", "cover"))
    assert os.path.exists(str(tmp_path / "weights.json"))
    w2 = Weights(path=str(tmp_path / "weights.json"))
    assert w2.get("entity:fixture alpha") == pytest.approx(1.10)


def test_unknown_action_rejected(tmp_path):
    w = _weights(tmp_path)
    with pytest.raises(ValueError):
        w.apply_decision(_lead(), TriageDecision("d1", "L1", "maybe"))


def test_adjusted_score_uses_learned_weights(tmp_path):
    w = _weights(tmp_path)
    lead = _lead()
    assert w.adjusted_score(lead) == pytest.approx(10.0)
    w.apply_decision(lead, TriageDecision("d1", "L1", "kill"))
    assert w.adjusted_score(lead) < 10.0


def test_features_capped_at_three_entities():
    lead = Lead(lead_id="L", title="t",
                entities=["a", "b", "c", "d", "e"], platforms=["youtube"])
    feats = lead_features(lead)
    assert sum(1 for f in feats if f.startswith("entity:")) == 3


def test_decision_logged_to_jsonl(tmp_path):
    store = JsonlStore("decisions", base=str(tmp_path))
    log_decision(store, TriageDecision("d1", "L1", "cover"))
    rows = store.read_all()
    assert len(rows) == 1 and rows[0]["action"] == "cover"
    assert rows[0]["lead_id"] == "L1"


def test_weights_file_is_plain_json(tmp_path):
    w = _weights(tmp_path)
    w.apply_decision(_lead(), TriageDecision("d1", "L1", "cover"))
    data = json.loads((tmp_path / "weights.json").read_text(encoding="utf-8"))
    assert data["version"] == 1 and "features" in data
