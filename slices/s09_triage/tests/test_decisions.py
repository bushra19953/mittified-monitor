"""Tests for one-click triage decisions + autosave (tasks 83, 84)."""

from __future__ import annotations

import json
import os

import pytest

from s09_triage import decisions as dec
from mittified_monitor.core.store import JsonlStore


def test_decide_cover_appends_log_and_state(data_dir):
    decision = dec.decide(data_dir, "lead-001", "cover")
    assert decision.lead_id == "lead-001"
    assert decision.action == "cover"
    assert decision.decided_at

    logged = JsonlStore("decisions", base=data_dir).read_all()
    assert len(logged) == 1
    assert logged[0]["action"] == "cover"
    assert logged[0]["lead_id"] == "lead-001"

    state = dec.read_triage_state(data_dir)
    assert state["lead-001"]["action"] == "cover"
    assert dec.decided_action(data_dir, "lead-001") == "cover"
    assert dec.decided_action(data_dir, "lead-002") is None


def test_each_click_autosaves_immediately(data_dir):
    dec.decide(data_dir, "lead-001", "watch")
    dec.decide(data_dir, "lead-002", "kill")
    state = dec.read_triage_state(data_dir)
    assert state["lead-001"]["action"] == "watch"
    assert state["lead-002"]["action"] == "kill"
    # Re-deciding overwrites the snapshot but appends to the log.
    dec.decide(data_dir, "lead-001", "cover")
    assert dec.read_triage_state(data_dir)["lead-001"]["action"] == "cover"
    assert len(JsonlStore("decisions", base=data_dir).read_all()) == 3


def test_invalid_action_and_empty_lead_raise(data_dir):
    with pytest.raises(ValueError):
        dec.decide(data_dir, "lead-001", "maybe")
    with pytest.raises(ValueError):
        dec.decide(data_dir, "   ", "cover")
    assert dec.read_triage_state(data_dir) == {}
    assert JsonlStore("decisions", base=data_dir).read_all() == []


def test_state_file_is_valid_json_after_every_click(data_dir):
    for i, action in enumerate(["cover", "watch", "kill"]):
        dec.decide(data_dir, f"lead-00{i + 1}", action)
        with open(os.path.join(data_dir, "triage_state.json"), encoding="utf-8") as f:
            payload = json.load(f)
        assert len(payload) == i + 1


def test_corrupt_state_reads_as_empty_and_recovers(data_dir):
    with open(os.path.join(data_dir, "triage_state.json"), "w") as f:
        f.write("{broken json")
    assert dec.read_triage_state(data_dir) == {}
    dec.decide(data_dir, "lead-001", "watch")
    assert dec.decided_action(data_dir, "lead-001") == "watch"


def test_missing_state_file_reads_as_empty(tmp_path):
    assert dec.read_triage_state(str(tmp_path)) == {}
