"""Tests for feud context + prior coverage verdicts (task 87)."""

from __future__ import annotations

from s09_triage import context as ctx_mod
from s09_triage import queue as queue_mod
from mittified_monitor.core.models import Cluster, Lead


def _lead(data_dir, lead_id):
    return queue_mod.load_leads(data_dir)[lead_id]


def test_escalation_when_feud_advanced_past_claim(data_dir):
    lead = _lead(data_dir, "lead-001")
    ctx = ctx_mod.load_feud_context(data_dir, lead)
    assert ctx.verdict == "escalation"  # cl-001 is phase "response"
    assert len(ctx.prior_feuds) == 1
    assert ctx.prior_feuds[0]["cluster_id"] == "cl-001"
    assert ctx.prior_feuds[0]["phase"] == "response"
    assert ctx.prior_coverage  # lead-008 covered A vs B before
    assert ctx.prior_coverage[0]["lead_id"] == "lead-008"


def test_recycled_when_coverage_fully_covers_and_no_advanced_feud(data_dir):
    lead = _lead(data_dir, "lead-002")
    ctx = ctx_mod.load_feud_context(data_dir, lead)
    # cl-002 is only phase "claim"; lead-009 covered exactly C before.
    assert ctx.verdict == "recycled"
    assert ctx.prior_coverage[0]["lead_id"] == "lead-009"


def test_new_when_no_history(data_dir):
    lead = _lead(data_dir, "lead-003")
    ctx = ctx_mod.load_feud_context(data_dir, lead)
    assert ctx.verdict == "new"
    assert ctx.prior_feuds == []
    assert ctx.prior_coverage == []


def test_verdict_pure_function_edges():
    lead = Lead(lead_id="l", entities=["@a", "@b"], title="t")
    # Advanced feud with no coverage -> escalation.
    ctx = ctx_mod.feud_context(
        lead,
        [Cluster("c1", entities=["@a", "@b"], phase="institutional")],
        [],
    )
    assert ctx.verdict == "escalation"
    # Partial coverage only (subset) + claim-phase feud -> escalation,
    # not recycled: the lead brings an entity never covered.
    ctx = ctx_mod.feud_context(
        lead,
        [Cluster("c1", entities=["@a", "@b"], phase="claim")],
        [Lead("old", entities=["@a"], status="covered", title="old")],
    )
    assert ctx.verdict == "escalation"
    # Same-entity coverage, no feud at all -> recycled.
    ctx = ctx_mod.feud_context(
        lead,
        [],
        [Lead("old", entities=["@a", "@b"], status="covered", title="old")],
    )
    assert ctx.verdict == "recycled"
    # Non-covered statuses are not coverage.
    ctx = ctx_mod.feud_context(
        lead, [], [Lead("old", entities=["@a", "@b"], status="new", title="old")]
    )
    assert ctx.verdict == "new"
    assert ctx.prior_coverage == []


def test_absent_history_files_read_as_new(tmp_path):
    lead = Lead(lead_id="l", entities=["@a"], title="t")
    ctx = ctx_mod.load_feud_context(str(tmp_path), lead)
    assert ctx.verdict == "new"
