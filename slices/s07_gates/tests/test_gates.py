"""Tests for gates.py (SOP tasks 65, 66, 69, 70)."""

from s07_gates.gates import (
    GATE_INVENTORY,
    GATES,
    GapFindings,
    GateContext,
    admit_cluster,
    admit_lead,
    context_from_packets,
    corroboration_gate,
    greenlit_feed,
    khabri_gap_gate,
    quarantine_gate,
    run_all_gates,
    single_clip_gate,
)
from mittified_monitor.core.models import Cluster
from tests.helpers import lead, pkt


def ctx(**kw) -> GateContext:
    base = GateContext(has_primary_receipt=True, receipt_kinds=["video"])
    for k, v in kw.items():
        setattr(base, k, v)
    return base


# --- task 65: Khabri 2.0 gap gate -------------------------------------------

def test_khabri_not_published_passes():
    assert khabri_gap_gate(ctx(khabri_published=False)).passed


def test_khabri_published_no_gap_blocked_with_named_reason():
    v = khabri_gap_gate(ctx(khabri_published=True, gap=GapFindings()))
    assert not v.passed
    assert v.blocked_reason == "khabri_already_published_no_gap"
    assert v.gate == "khabri_gap_gate"


def test_khabri_published_no_gap_findings_object_blocked():
    v = khabri_gap_gate(ctx(khabri_published=True, gap=None))
    assert not v.passed
    assert v.blocked_reason == "khabri_already_published_no_gap"


def test_khabri_published_unanswered_comment_gap_passes():
    gap = GapFindings(
        unanswered_comment_gap=True, gap_phrases=["proof?", "full clip?"]
    )
    v = khabri_gap_gate(ctx(khabri_published=True, gap=gap))
    assert v.passed
    assert "unanswered_comment_gap" in v.detail["gaps_found"]
    assert v.detail["gap_phrases"] == ["proof?", "full clip?"]


def test_khabri_published_missing_receipt_gap_passes():
    gap = GapFindings(missing_primary_receipt=True)
    assert khabri_gap_gate(ctx(khabri_published=True, gap=gap)).passed


def test_khabri_published_skipped_origin_gap_passes():
    gap = GapFindings(skipped_upstream_origin=True)
    assert khabri_gap_gate(ctx(khabri_published=True, gap=gap)).passed


# --- task 66: external-corroboration gate -----------------------------------

def test_self_claim_arrest_without_corroboration_blocked():
    v = corroboration_gate(
        ctx(claim_kind="arrest", self_claim_only=True, corroboration=[])
    )
    assert not v.passed
    assert v.blocked_reason == "unverified_self_claim_needs_corroboration"


def test_self_claim_boycott_and_breakup_blocked():
    for kind in ("boycott", "breakup"):
        v = corroboration_gate(ctx(claim_kind=kind, self_claim_only=True))
        assert not v.passed


def test_self_claim_arrest_with_news_corroboration_passes():
    v = corroboration_gate(
        ctx(claim_kind="arrest", self_claim_only=True, corroboration=["news"])
    )
    assert v.passed
    assert v.detail["corroboration"] == ["news"]


def test_self_claim_with_witness_fir_or_receipt_passes():
    for kind in ("witness", "fir", "third_party_receipt"):
        v = corroboration_gate(
            ctx(claim_kind="breakup", self_claim_only=True, corroboration=[kind])
        )
        assert v.passed, kind


def test_unknown_corroboration_kind_does_not_count():
    v = corroboration_gate(
        ctx(claim_kind="arrest", self_claim_only=True, corroboration=["a friend said"])
    )
    assert not v.passed


def test_non_stakes_claim_passes_without_corroboration():
    v = corroboration_gate(ctx(claim_kind="new_video", self_claim_only=True))
    assert v.passed
    v = corroboration_gate(ctx(claim_kind="arrest", self_claim_only=False))
    assert v.passed  # reported by someone else, not a self-claim


# --- task 69: single-clip filter ---------------------------------------------

def test_isolated_single_clip_blocked():
    v = single_clip_gate(ctx(packet_count=1, platform_count=1, spillover=[]))
    assert not v.passed
    assert v.blocked_reason == "isolated_single_clip_no_spillover"


def test_single_clip_with_spillover_passes():
    for signal in (
        "deleted_upload",
        "sponsor_action",
        "legal_action",
        "multi_creator_response",
    ):
        v = single_clip_gate(
            ctx(packet_count=1, platform_count=1, spillover=[signal])
        )
        assert v.passed, signal


def test_multi_packet_or_multi_platform_passes():
    assert single_clip_gate(ctx(packet_count=2, platform_count=1)).passed
    assert single_clip_gate(ctx(packet_count=1, platform_count=2)).passed


# --- task 70: quarantine gate -------------------------------------------------

def test_quarantine_no_receipt_blocked():
    v = quarantine_gate(ctx(has_primary_receipt=False, receipt_kinds=[]))
    assert not v.passed
    assert v.blocked_reason == "no_primary_receipt_quarantine"


def test_quarantine_with_receipt_passes():
    assert quarantine_gate(ctx(has_primary_receipt=True)).passed


# --- registry: run_all_gates --------------------------------------------------

def test_run_all_gates_first_failure_wins_in_registry_order():
    # No receipt AND Khabri published: quarantine (first in registry) wins.
    v = run_all_gates(
        ctx(has_primary_receipt=False, khabri_published=True, gap=GapFindings())
    )
    assert v.gate == "quarantine_gate"
    assert v.blocked_reason == "no_primary_receipt_quarantine"


def test_run_all_gates_all_pass():
    v = run_all_gates(ctx(packet_count=3, platform_count=2))
    assert v.passed
    assert v.gate == "all"
    assert v.blocked_reason == ""


# --- entry points --------------------------------------------------------------

def test_admit_lead_blocked_sets_reason_and_quarantines():
    ld = lead()
    v = admit_lead(ld, ctx(has_primary_receipt=False))
    assert not v.passed
    assert ld.blocked_reason == "no_primary_receipt_quarantine"
    assert ld.status == "quarantined"


def test_admit_lead_non_quarantine_block_keeps_status():
    ld = lead()
    v = admit_lead(ld, ctx(khabri_published=True, gap=GapFindings(), packet_count=3))
    assert not v.passed
    assert ld.blocked_reason == "khabri_already_published_no_gap"
    assert ld.status == "new"  # blocked, but not quarantined


def test_admit_lead_pass_clears_blocked_reason():
    ld = lead()
    ld.blocked_reason = "stale reason"
    v = admit_lead(ld, ctx(packet_count=3, platform_count=2))
    assert v.passed
    assert ld.blocked_reason == ""


def test_greenlit_feed_excludes_blocked_despite_high_score():
    hot = lead("lead-hot", score=99.9)
    ok = lead("lead-ok", score=10.0)
    contexts = {
        "lead-hot": ctx(khabri_published=True, gap=GapFindings(), packet_count=3),
        "lead-ok": ctx(packet_count=3, platform_count=2),
    }
    out = greenlit_feed([hot, ok], contexts)
    assert [l.lead_id for l in out] == ["lead-ok"]
    assert hot.blocked_reason == "khabri_already_published_no_gap"


def test_greenlit_feed_fail_closed_without_context():
    ld = lead("lead-nocontext")
    out = greenlit_feed([ld], {})
    assert out == []
    assert ld.blocked_reason == "no_gate_context_fail_closed"


def test_greenlit_feed_quarantines_blocked_lead():
    ld = lead("lead-q")
    out = greenlit_feed([ld], {"lead-q": ctx(has_primary_receipt=False)})
    assert out == []
    assert ld.status == "quarantined"
    assert ld.blocked_reason == "no_primary_receipt_quarantine"


def test_admit_cluster_passes_and_fails():
    cluster = Cluster(cluster_id="cluster-001", packet_ids=["p1", "p2"])
    packets = [
        pkt("p1", "CreatorAlpha post", ["CreatorAlpha"], kind="clip"),
        pkt(
            "p2",
            "CreatorBeta response",
            ["CreatorBeta"],
            platform="instagram",
            handle="CreatorBeta",
            kind="clip",
        ),
    ]
    assert admit_cluster(cluster, packets).passed
    # same cluster, but Khabri already published it with no gap
    v = admit_cluster(cluster, packets, khabri_published=True, gap=GapFindings())
    assert not v.passed
    assert v.blocked_reason == "khabri_already_published_no_gap"


def test_context_from_packets_derives_counts_and_receipts():
    packets = [
        pkt("p1", "CreatorAlpha post", ["CreatorAlpha"], kind="clip"),
        pkt(
            "p2",
            "CreatorBeta response",
            ["CreatorBeta"],
            platform="instagram",
            handle="CreatorBeta",
            kind="clip",
        ),
        pkt(
            "p3",
            "CreatorAlpha follow up deleted",
            ["CreatorAlpha"],
            kind="clip",
            metrics={"deleted": True},
        ),
    ]
    c = context_from_packets(packets)
    assert c.packet_count == 3
    assert c.platform_count == 2
    assert "multi_creator_response" in c.spillover
    assert "deleted_upload" in c.spillover
    assert c.has_primary_receipt
    assert c.receipt_kinds == ["video"]


def test_context_from_packets_screenshot_and_news_receipts():
    shot = pkt(
        "p1",
        "screenshot post",
        ["CreatorAlpha"],
        metrics={"has_screenshot": True},
    )
    news = pkt(
        "p2",
        "news report",
        ["CreatorAlpha"],
        platform="news",
        kind="post",
        handle="NewsDesk",
    )
    c = context_from_packets([shot, news])
    assert c.has_primary_receipt
    assert sorted(c.receipt_kinds) == ["news_report", "screenshot"]


def test_context_from_packets_no_receipt_when_only_comments():
    comment = pkt(
        "p1",
        "heated comment thread",
        ["CreatorAlpha"],
        kind="comment_thread",
        platform="x",
    )
    c = context_from_packets([comment])
    assert not c.has_primary_receipt
    assert c.receipt_kinds == []


def test_context_from_packets_podcast_with_url_is_audio_receipt():
    episode = pkt(
        "p1",
        "fictional podcast episode",
        ["CreatorAlpha"],
        kind="podcast",
        platform="podcasts",
    )
    c = context_from_packets([episode])
    assert c.has_primary_receipt
    assert c.receipt_kinds == ["audio"]
    assert quarantine_gate(c).passed


def test_context_from_packets_reel_with_url_is_video_receipt():
    reel = pkt(
        "p1",
        "fictional short reel",
        ["CreatorAlpha"],
        kind="reel",
        platform="facebook",
    )
    c = context_from_packets([reel])
    assert c.has_primary_receipt
    assert c.receipt_kinds == ["video"]
    assert quarantine_gate(c).passed


def test_context_from_packets_plain_post_with_url_is_no_receipt():
    """FIX 2 (2026-12-06): a plain text post with a URL is rumor, not a
    video receipt — the scorer (s08 evidence.classify_packet_evidence)
    treats posts as rumor, so the gates must not admit on them."""
    post = pkt("p1", "text-only post", ["CreatorAlpha"], kind="post")
    c = context_from_packets([post])
    assert not c.has_primary_receipt
    assert c.receipt_kinds == []
    v = quarantine_gate(c)
    assert not v.passed
    assert v.blocked_reason == "no_primary_receipt_quarantine"


def test_context_from_packets_podcast_and_reel_without_url_no_receipt():
    import dataclasses

    for kind in ("podcast", "reel"):
        packet = dataclasses.replace(pkt("p1", "url-less item", ["CreatorAlpha"], kind=kind), source_url="")
        c = context_from_packets([packet])
        assert not c.has_primary_receipt
        assert c.receipt_kinds == []
        v = quarantine_gate(c)
        assert not v.passed
        assert v.blocked_reason == "no_primary_receipt_quarantine"
