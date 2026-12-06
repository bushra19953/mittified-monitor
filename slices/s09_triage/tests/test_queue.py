"""Tests for the morning queue (SOP tasks 81, 82)."""

from __future__ import annotations

import json
import os

from s09_triage import queue as queue_mod
from mittified_monitor.core.models import Lead, from_dict


def _leads_by_id(data_dir):
    return queue_mod.load_leads(data_dir)


def test_shortlist_excludes_blocked_quarantined_terminal_and_expired(data_dir, now):
    q = queue_mod.build_morning_queue(base=data_dir, now=now)
    ids = [lead.lead_id for lead in q.shortlist]
    assert "lead-004" not in ids  # blocked by gate
    assert "lead-005" not in ids  # quarantined
    assert "lead-006" not in ids  # 48h flat expired
    assert "lead-008" not in ids  # already covered
    assert "lead-009" not in ids  # already covered
    assert set(ids) == {"lead-001", "lead-002", "lead-003", "lead-007"}
    assert "lead-006" in q.expired_ids
    assert q.total_considered == 4


def test_shortlist_sorted_by_score_then_temperature(data_dir, now):
    q = queue_mod.build_morning_queue(base=data_dir, now=now)
    ids = [lead.lead_id for lead in q.shortlist]
    # Score desc: 003 (91), 001 (82), 002 (74), 007 (60).
    assert ids == ["lead-003", "lead-001", "lead-002", "lead-007"]


def test_temperature_breaks_score_ties(data_dir, now):
    leads = _leads_by_id(data_dir)
    a = leads["lead-002"]  # rivalry, 74
    b = leads["lead-003"]  # curiosity, 91
    tie_a = from_dict(Lead, {**vars(a), "score": 80.0})
    tie_b = from_dict(Lead, {**vars(b), "score": 80.0})
    assert queue_mod.sort_key(tie_a) < queue_mod.sort_key(tie_b)  # rivalry first


def test_review_budget_within_three_minutes(data_dir, now):
    q = queue_mod.build_morning_queue(base=data_dir, now=now)
    assert q.estimated_review_seconds == len(q.shortlist) * 30
    assert q.review_budget_ok
    assert q.estimated_review_seconds <= 180


def test_flash_fires_on_two_surface_3x_spike(data_dir, now):
    q = queue_mod.build_morning_queue(base=data_dir, now=now)
    assert q.flash is not None
    assert q.flash.lead_id == "lead-001"
    assert "4.1x" in q.flash_reason
    assert "instagram" in q.flash_reason and "youtube" in q.flash_reason


def test_flash_only_once_per_day(data_dir, now):
    first = queue_mod.build_morning_queue(base=data_dir, now=now)
    assert first.flash is not None
    second = queue_mod.build_morning_queue(base=data_dir, now=now)
    assert second.flash is None
    assert "already issued" in second.flash_reason
    # State persisted on disk, not just in memory.
    state = queue_mod.read_flash_state(data_dir)
    assert state["lead_id"] == "lead-001"
    assert state["date"] == "2026-12-06"


def test_flash_needs_two_surfaces(data_dir, now):
    # lead-003 spikes 5x but on youtube alone — not a flash.
    leads = _leads_by_id(data_dir)
    readings = queue_mod.load_velocity_readings(data_dir)
    only_003 = [r for r in readings if r.lead_id == "lead-003"]
    flash, reason = queue_mod.detect_flash(leads, only_003, {}, now)
    assert flash is None
    assert "2+ surfaces" in reason


def test_flash_needs_ratio_and_window(data_dir, now):
    leads = _leads_by_id(data_dir)
    weak = [
        queue_mod.VelocityReading("lead-001", "youtube", 25000, 10000, 60,
                                  "2026-12-06T08:30:00+00:00"),  # 2.5x < 3x
        queue_mod.VelocityReading("lead-001", "instagram", 41000, 10000, 90,
                                  "2026-12-06T08:35:00+00:00"),
    ]
    flash, _ = queue_mod.detect_flash(leads, weak, {}, now)
    assert flash is None
    stale_window = [
        queue_mod.VelocityReading("lead-001", "youtube", 35000, 10000, 180,
                                  "2026-12-06T08:30:00+00:00"),  # 180 min > 120
        queue_mod.VelocityReading("lead-001", "instagram", 41000, 10000, 90,
                                  "2026-12-06T08:35:00+00:00"),
    ]
    flash, _ = queue_mod.detect_flash(leads, stale_window, {}, now)
    assert flash is None


def test_no_velocity_feed_means_no_flash(tmp_path, now):
    flash, reason = queue_mod.detect_flash({}, [], {}, now)
    assert flash is None
    assert "no lead cleared" in reason


def test_latest_lead_wins(data_dir):
    records = [
        {"lead_id": "x", "title": "old", "score": 1.0},
        {"lead_id": "x", "title": "new", "score": 2.0},
        {"lead_id": "y", "title": "only", "score": 3.0},
        "not-a-dict",
    ]
    latest = queue_mod.latest_leads(records)
    assert latest["x"].title == "new"
    assert latest["y"].score == 3.0


def test_config_override_and_corrupt_config(data_dir, now, tmp_path):
    with open(os.path.join(data_dir, "triage_config.json"), "w") as f:
        json.dump({"shortlist_size": 2}, f)
    q = queue_mod.build_morning_queue(base=data_dir, now=now)
    assert len(q.shortlist) == 2
    assert q.estimated_review_seconds == 60

    with open(os.path.join(data_dir, "triage_config.json"), "w") as f:
        f.write("{not json")
    q = queue_mod.build_morning_queue(base=data_dir, now=now)
    assert len(q.shortlist) == 4  # falls back to constants, never crashes


def test_ready_gate_excludes_no_receipt_lead_with_named_reason(tmp_path, now):
    """Task 92: the queue only serves ready-to-cut leads (build_shortlist
    runs inside build_morning_queue); a lead with no primary receipt is
    excluded and the exclusion names its reason on queue.excluded."""
    from mittified_monitor.core.store import JsonlStore

    base = str(tmp_path)
    ready = {
        "lead_id": "ready-1", "title": "Ready fixture story",
        "entities": ["@fixture_creator_a"], "platforms": ["youtube"],
        "earliest_receipt_at": "2026-12-06T07:30:00+00:00",
        "earliest_receipt_url": "https://example.invalid/watch?v=ready1",
        "score": 80.0, "signal_to_noise": 2.0, "temperature": "outrage",
        "status": "new", "created_at": "2026-12-06T06:00:00+00:00",
    }
    no_receipt = {
        "lead_id": "no-receipt-1", "title": "Chatter with no receipt",
        "entities": ["@fixture_creator_b"], "platforms": ["x"],
        "earliest_receipt_at": "", "earliest_receipt_url": "",
        "score": 95.0, "signal_to_noise": 5.0, "temperature": "outrage",
        "status": "new", "created_at": "2026-12-06T06:00:00+00:00",
    }
    store = JsonlStore("leads", base=base)
    store.append(ready)
    store.append(no_receipt)
    q = queue_mod.build_morning_queue(base=base, now=now)
    ids = [lead.lead_id for lead in q.shortlist]
    assert ids == ["ready-1"]  # higher score, no receipt still loses
    assert ("no-receipt-1", "no primary receipt") in q.excluded
    assert q.total_considered == 2  # considered, then gated out


def test_ready_gate_excludes_low_snr_lead_with_named_reason(tmp_path, now):
    """Task 92: SNR < 1.0 is not ready-to-cut, however high the score."""
    from mittified_monitor.core.store import JsonlStore

    base = str(tmp_path)
    store = JsonlStore("leads", base=base)
    store.append({
        "lead_id": "rumor-1", "title": "High-score rumour",
        "entities": ["@fixture_creator_a"], "platforms": ["youtube"],
        "earliest_receipt_at": "2026-12-06T07:30:00+00:00",
        "earliest_receipt_url": "https://example.invalid/watch?v=rumor1",
        "score": 99.0, "signal_to_noise": 0.4, "temperature": "outrage",
        "status": "new", "created_at": "2026-12-06T06:00:00+00:00",
    })
    q = queue_mod.build_morning_queue(base=base, now=now)
    assert q.shortlist == []
    assert q.excluded == [("rumor-1", "signal-to-noise 0.40 < 1.0")]


def _append_podcast_only_lead(base, *, link_packets=True):
    """Append a podcast-only lead (all three flags stamped, score 2.0,
    SNR 2.0) with two podcast episodes to the fixture data dir."""
    from mittified_monitor.core.store import JsonlStore

    JsonlStore("leads", base=base).append({
        "lead_id": "lead-010",
        "title": "Fixture podcast: two episodes on one story",
        "entities": ["@fixture_creator_pod"],
        "platforms": ["podcasts"],
        "earliest_receipt_at": "2026-12-06T07:00:00+00:00",
        "earliest_receipt_url": "https://example.invalid/ep1",
        "score": 2.0, "signal_to_noise": 2.0, "temperature": "",
        "status": "new",
        "missing_evidence": [
            "[MISSING_EVIDENCE] primary_video",
            "[MISSING_EVIDENCE] screenshot",
            "[MISSING_EVIDENCE] news_report",
        ],
        "created_at": "2026-12-06T06:00:00+00:00",
    })
    store = JsonlStore("packets", base=base)
    for pid, url in (("pkt-010a", "https://example.invalid/ep1"),
                     ("pkt-010b", "https://example.invalid/ep2")):
        store.append({
            "packet_id": pid, "source_url": url,
            "captured_at": "2026-12-06T07:00:00+00:00",
            "creator_handle": "@fixture_creator_pod",
            "platform": "podcasts", "kind": "podcast",
            "text": "Fixture podcast episode.", "metrics": {},
        })
    if link_packets:
        JsonlStore("clusters", base=base).append({
            "cluster_id": "cl-010", "lead_id": "lead-010",
            "packet_ids": ["pkt-010a", "pkt-010b"],
        })


def test_decision2_podcast_only_lead_enters_morning_queue(data_dir, now):
    """DECISION 2 (2026-12-06): a podcast-only lead reaches the
    morning queue through the real queue path — the queue builder
    passes the lead's packets to the shortlist gate, so the podcast
    primary receipt satisfies the evidence gate."""
    _append_podcast_only_lead(data_dir)
    q = queue_mod.build_morning_queue(base=data_dir, now=now)
    ids = [lead.lead_id for lead in q.shortlist]
    assert "lead-010" in ids
    assert ("lead-010", "") not in q.excluded
    assert q.total_considered == 5


def test_decision2_podcast_only_lead_blocked_without_cluster_link(data_dir, now):
    """Without the clusters.jsonl join the queue cannot see the lead's
    packets, so the gate falls back to its flags-only reading and
    the podcast-only lead stays out — with a named reason, never
    silently."""
    _append_podcast_only_lead(data_dir, link_packets=False)
    q = queue_mod.build_morning_queue(base=data_dir, now=now)
    ids = [lead.lead_id for lead in q.shortlist]
    assert "lead-010" not in ids
    assert any(lead_id == "lead-010" and "missing evidence" in reason
               for lead_id, reason in q.excluded)
