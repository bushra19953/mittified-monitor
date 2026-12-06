"""Tests for run_gates_stage (Stage 3 pipeline entry point).

Runs against throwaway tmp dirs only — fixtures from tests.helpers,
no network, no real handles, no real data.
"""

import json
import os

from mittified_monitor.core.models import AssetPacket, to_dict
from mittified_monitor.core.store import JsonlStore
from s07_gates.gates import run_gates_stage
from tests.helpers import pkt


def _seed_packets(base: str, packets: list[AssetPacket]) -> None:
    store = JsonlStore("packets", base)
    for p in packets:
        store.append(to_dict(p))


def _read(base: str, name: str) -> list[dict]:
    return JsonlStore(name, base).read_all()


def _multi_packet_cluster() -> list[AssetPacket]:
    """Two packets, shared entity, two platforms -> passes every gate."""
    a = pkt("p1", "CreatorAlpha responds to CreatorBeta",
            ["CreatorAlpha", "CreatorBeta"])
    b = pkt("p2", "CreatorBeta replies to CreatorAlpha",
            ["CreatorAlpha", "CreatorBeta"],
            at="2026-12-01T20:00:00+00:00",
            platform="instagram", handle="CreatorBeta")
    return [a, b]


def test_admitted_cluster_writes_new_lead(tmp_path):
    base = str(tmp_path)
    _seed_packets(base, _multi_packet_cluster())
    result = run_gates_stage(base)

    assert result["clusters"] == 1
    assert result["admitted"] == 1
    assert result["quarantined"] == 0
    assert result["blocked_reasons"] == {}
    assert result["leads_written"] == 1

    leads = _read(base, "leads")
    assert len(leads) == 1
    lead = leads[0]
    assert lead["lead_id"] == "lead-cluster-001"
    assert lead["status"] == "new"
    assert lead["blocked_reason"] == ""
    assert lead["title"] == "CreatorAlpha responds to CreatorBeta"
    assert lead["entities"] == ["creatoralpha", "creatorbeta"]
    assert lead["platforms"] == ["instagram", "youtube"]
    assert lead["earliest_receipt_at"] == "2026-12-01T10:00:00+00:00"
    assert lead["earliest_receipt_url"] == "https://example.test/watch/p1"
    assert lead["created_at"]


def test_single_clip_cluster_is_quarantined_with_reason(tmp_path):
    base = str(tmp_path)
    _seed_packets(base, [pkt("p1", "CreatorAlpha solo vlog",
                             ["CreatorAlpha"])])
    result = run_gates_stage(base)

    assert result["clusters"] == 1
    assert result["admitted"] == 0
    assert result["quarantined"] == 1
    assert result["blocked_reasons"] == {
        "isolated_single_clip_no_spillover": 1}

    leads = _read(base, "leads")
    assert len(leads) == 1
    assert leads[0]["status"] == "quarantined"
    assert leads[0]["blocked_reason"] == "isolated_single_clip_no_spillover"


def test_no_receipt_cluster_quarantined_by_quarantine_gate(tmp_path):
    base = str(tmp_path)
    # count_snapshot with no URL and no screenshot: no primary receipt,
    # so the quarantine gate (first in registry order) fires.
    p = pkt("p1", "CreatorAlpha count snapshot", ["CreatorAlpha"],
            kind="count_snapshot")
    p.source_url = ""
    q = pkt("p2", "CreatorBeta count snapshot", ["CreatorAlpha", "CreatorBeta"],
            kind="count_snapshot", at="2026-12-01T12:00:00+00:00",
            platform="instagram", handle="CreatorBeta")
    q.source_url = ""
    _seed_packets(base, [p, q])
    result = run_gates_stage(base)

    assert result["clusters"] == 1
    assert result["quarantined"] == 1
    assert result["blocked_reasons"] == {"no_primary_receipt_quarantine": 1}
    leads = _read(base, "leads")
    assert leads[0]["status"] == "quarantined"
    assert leads[0]["blocked_reason"] == "no_primary_receipt_quarantine"


def test_audit_rows_record_per_gate_verdicts(tmp_path):
    base = str(tmp_path)
    _seed_packets(base, _multi_packet_cluster())
    _seed_packets(base, [pkt("p3", "CreatorGamma solo", ["CreatorGamma"],
                             at="2026-12-02T10:00:00+00:00",
                             handle="CreatorGamma")])
    result = run_gates_stage(base)
    assert result["clusters"] == 2

    rows = _read(base, "gated_stories")
    assert len(rows) == 2
    by_cluster = {r["cluster_id"]: r for r in rows}
    admitted_row = by_cluster["cluster-001"]
    assert admitted_row["passed"] is True
    assert admitted_row["blocked_reason"] == ""
    assert admitted_row["lead_id"] == "lead-cluster-001"
    assert set(admitted_row["gate_verdicts"]) == {
        "quarantine_gate", "khabri_gap_gate", "corroboration_gate",
        "single_clip_gate"}
    assert all(v["passed"] for v in admitted_row["gate_verdicts"].values())

    refused_row = by_cluster["cluster-002"]
    assert refused_row["passed"] is False
    assert refused_row["verdict_gate"] == "single_clip_gate"
    assert refused_row["blocked_reason"] == "isolated_single_clip_no_spillover"
    assert refused_row["gate_verdicts"]["single_clip_gate"]["passed"] is False
    assert refused_row["gate_verdicts"]["quarantine_gate"]["passed"] is True


def test_rerun_does_not_duplicate_leads_or_audit_rows(tmp_path):
    base = str(tmp_path)
    _seed_packets(base, _multi_packet_cluster())
    first = run_gates_stage(base)
    second = run_gates_stage(base)

    assert first["leads_written"] == 1
    assert second["leads_written"] == 0
    assert second["gated_stories_written"] == 0
    # Evaluation still runs on the re-run; only the writes are deduped.
    assert second["clusters"] == 1
    assert second["admitted"] == 1
    assert len(_read(base, "leads")) == 1
    assert len(_read(base, "gated_stories")) == 1


def test_empty_packets_returns_zeros_and_writes_nothing(tmp_path):
    base = str(tmp_path)
    result = run_gates_stage(base)
    assert result == {
        "clusters": 0, "admitted": 0, "quarantined": 0,
        "blocked_reasons": {}, "leads_written": 0,
        "gated_stories_written": 0}
    assert not os.path.exists(os.path.join(base, "leads.jsonl"))
    assert not os.path.exists(os.path.join(base, "gated_stories.jsonl"))


def test_every_refusal_names_blocked_reason(tmp_path):
    """No path admits or refuses silently: every quarantined lead and
    every audit row carries a named blocked_reason."""
    base = str(tmp_path)
    _seed_packets(base, [pkt("p1", "CreatorAlpha solo", ["CreatorAlpha"]),
                         pkt("p2", "CreatorBeta solo", ["CreatorBeta"],
                             handle="CreatorBeta")])
    result = run_gates_stage(base)
    assert result["quarantined"] == 2
    for lead in _read(base, "leads"):
        assert lead["status"] == "quarantined"
        assert lead["blocked_reason"]
    for row in _read(base, "gated_stories"):
        assert row["blocked_reason"]
        assert row["verdict_gate"] in row["gate_verdicts"]
