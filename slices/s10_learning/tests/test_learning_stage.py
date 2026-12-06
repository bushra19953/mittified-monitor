"""Tests: stage-6 learning loop (run_learning_stage). Fixtures only, no network."""

import json
import os

from mittified_monitor.core.models import Lead
from mittified_monitor.core.store import JsonlStore
from s10_learning.learning import Weights, run_learning_stage

KHABRI_FEED = "https://www.youtube.com/feeds/videos.xml?channel_id=UCud90kujwIuVfxWUhzegBrQ"


def _seed_lead(base, lead_id="L1", entities=("Fixture Alpha",),
               platforms=("youtube",), temperature="outrage"):
    JsonlStore("leads", base=base).append({
        "lead_id": lead_id, "title": "fixture lead",
        "entities": list(entities), "platforms": list(platforms),
        "temperature": temperature, "score": 10.0, "status": "new",
        "created_at": "2026-12-06T00:00:00+00:00",
    })


def _seed_decision(base, decision_id="d1", lead_id="L1", action="cover"):
    JsonlStore("decisions", base=base).append({
        "decision_id": decision_id, "lead_id": lead_id, "action": action,
        "decided_at": "2026-12-06T01:00:00+00:00", "actor": "zubair",
    })


def _seed_khabri_packet(base, url, published):
    JsonlStore("packets", base=base).append({
        "packet_id": f"rss-{abs(hash(url)) % 10**10:010d}",
        "source_url": url, "captured_at": "2026-12-06T06:00:00+00:00",
        "creator_handle": "Khabri 2.0", "platform": "youtube",
        "kind": "post", "text": "fixture khabri video",
        "metrics": {"published": published, "feed_url": KHABRI_FEED},
    })


def test_zero_decisions_is_honest_and_creates_no_weights(tmp_path):
    result = run_learning_stage(base=str(tmp_path))
    assert result["decisions_seen"] == 0
    assert result["weights_updated"] is False
    assert result["decisions_applied"] == 0
    assert result["gaps_found"] == 0
    assert result["miss_audit"]["summary"] == "no peer data, nothing to audit"
    assert not os.path.exists(str(tmp_path / "weights.json"))


def test_decision_updates_weights_and_rerun_is_idempotent(tmp_path):
    base = str(tmp_path)
    _seed_lead(base)
    _seed_decision(base)
    first = run_learning_stage(base=base)
    assert first["decisions_seen"] == 1
    assert first["decisions_applied"] == 1
    assert first["weights_updated"] is True
    assert Weights(path=os.path.join(base, "weights.json")).get("platform:youtube") == 1.10
    second = run_learning_stage(base=base)
    assert second["decisions_applied"] == 0
    assert second["decisions_skipped_already_applied"] == 1
    assert second["weights_updated"] is False
    assert Weights(path=os.path.join(base, "weights.json")).get("platform:youtube") == 1.10


def test_decision_with_missing_lead_is_skipped_not_invented(tmp_path):
    base = str(tmp_path)
    _seed_decision(base, lead_id="NOPE")
    result = run_learning_stage(base=base)
    assert result["decisions_seen"] == 1
    assert result["decisions_skipped_missing_lead"] == 1
    assert result["weights_updated"] is False
    assert not os.path.exists(str(tmp_path / "weights.json"))


def test_unknown_action_is_skipped(tmp_path):
    base = str(tmp_path)
    _seed_lead(base)
    _seed_decision(base, action="maybe")
    result = run_learning_stage(base=base)
    assert result["decisions_skipped_unknown_action"] == 1
    assert result["weights_updated"] is False


def test_old_khabri_video_is_a_gap_and_deduped_on_rerun(tmp_path):
    base = str(tmp_path)
    _seed_khabri_packet(base, "https://www.youtube.com/watch?v=OLD1",
                        "2026-11-01T00:00:00+00:00")
    first = run_learning_stage(base=base)
    assert first["gaps_found"] == 1
    assert first["gap_candidates_recorded"] == 1
    rows = JsonlStore("gap_candidates", base=base).read_all()
    assert len(rows) == 1 and rows[0]["channel"] == "Khabri 2.0"
    second = run_learning_stage(base=base)
    assert second["gaps_found"] == 1
    assert second["gap_candidates_recorded"] == 0
    assert len(JsonlStore("gap_candidates", base=base).read_all()) == 1


def test_fresh_khabri_video_is_not_a_gap(tmp_path):
    base = str(tmp_path)
    _seed_khabri_packet(base, "https://www.youtube.com/watch?v=NEW1",
                        "2026-12-05T00:00:00+00:00")
    result = run_learning_stage(base=base)
    assert result["gaps_found"] == 0
    assert result["gap_candidates_recorded"] == 0


def test_miss_audit_runs_when_peer_data_exists(tmp_path):
    base = str(tmp_path)
    _seed_lead(base, entities=("Fixture Alpha",))
    JsonlStore("peer_items", base=base).append({
        "peer": "fixture peer", "title": "a story we missed",
        "entities": ["Missed Creator"], "slang": ["fixture-slang"],
        "region": "gaming", "published_at": "2026-12-05T00:00:00+00:00",
        "views": 100,
    })
    result = run_learning_stage(base=base)
    audit = result["miss_audit"]
    assert audit["checked_peers"] == 1
    assert audit["missed_items"] == 1
    assert audit["missed_creators"] == 1
    assert audit["missed_slang"] == 1
    assert "checked 1 peer items" in audit["summary"]
    assert len(JsonlStore("candidates", base=base).read_all()) == 1
    assert len(JsonlStore("miss_audits", base=base).read_all()) == 1


def test_learning_state_ledger_records_runs(tmp_path):
    base = str(tmp_path)
    run_learning_stage(base=base)
    run_learning_stage(base=base)
    state = json.loads((tmp_path / "learning_state.json").read_text(encoding="utf-8"))
    assert state["runs"] == 2
    assert state["applied_decision_ids"] == []
    assert state["last_run_at"]


def test_result_has_required_keys(tmp_path):
    result = run_learning_stage(base=str(tmp_path))
    for key in ("decisions_seen", "weights_updated", "gaps_found", "miss_audit"):
        assert key in result
