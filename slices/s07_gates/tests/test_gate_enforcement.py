"""Gate-enforcement audit tests (gate_enforcement_audit skill).

Proves, on throwaway fixture records only:
  - the registry lists every gate and every entry point enforces it;
  - a blocked record is refused with a NAMED reason on EVERY entry point;
  - there is no bypass flag / force parameter anywhere on the gate paths;
  - a gate result is never computed-but-unread (the verdict decides the
    outcome at each entry point, even for a high-score lead);
  - a negative test still refuses after the record is re-evaluated
    (no stale-tab masking), and a genuinely fixed record then passes.
"""

import inspect

import s07_gates.gates as gates_mod
from s07_gates.gates import (
    GATES,
    GATE_INVENTORY,
    GapFindings,
    GateContext,
    admit_cluster,
    admit_lead,
    greenlit_feed,
    run_all_gates,
)
from mittified_monitor.core.models import Cluster
from tests.helpers import lead, pkt


def test_registry_lists_every_gate_and_entry_point():
    assert [g.__name__ for g in GATES] == [
        "quarantine_gate",
        "khabri_gap_gate",
        "corroboration_gate",
        "single_clip_gate",
        "relevance_gate",
    ]
    assert set(GATE_INVENTORY) == {g.__name__ for g in GATES}
    for name, entry in GATE_INVENTORY.items():
        assert entry["blocks"], name
        assert entry["reads"], name
        assert set(entry["entry_points"]) == {
            "admit_lead",
            "admit_cluster",
            "greenlit_feed",
        }, name


def test_no_bypass_parameter_on_any_gate_path():
    for fn in (run_all_gates, admit_lead, admit_cluster, greenlit_feed):
        params = set(inspect.signature(fn).parameters)
        assert not (params & {"force", "skip_gates", "skip", "bypass", "override"}), fn
    # and no bypass flag hiding in the module source
    import pathlib

    src = pathlib.Path(gates_mod.__file__).read_text(encoding="utf-8")
    for token in ("force=True", "skip_gates", "bypass=True"):
        assert token not in src


def _blocked_lead_and_context():
    """A throwaway lead blocked by the Khabri gate, with its context."""
    ld = lead("lead-blocked", score=99.9)
    ctx = GateContext(
        has_primary_receipt=True,
        receipt_kinds=["video"],
        khabri_published=True,
        gap=GapFindings(),
        packet_count=3,
        platform_count=2,
    )
    return ld, ctx


def test_blocked_record_refused_on_every_entry_point_with_named_reason():
    ld, ctx = _blocked_lead_and_context()
    packets = [
        pkt("p1", "CreatorAlpha post", ["CreatorAlpha"], kind="clip"),
        pkt("p2", "CreatorBeta post", ["CreatorBeta"], handle="CreatorBeta",
            kind="clip"),
        pkt("p3", "CreatorAlpha post", ["CreatorAlpha"], kind="clip"),
    ]
    cluster = Cluster(cluster_id="cluster-001", packet_ids=["p1", "p2", "p3"])

    v1 = admit_lead(ld, ctx)
    assert not v1.passed and v1.blocked_reason == "khabri_already_published_no_gap"
    assert ld.blocked_reason == "khabri_already_published_no_gap"

    v2 = admit_cluster(cluster, packets, khabri_published=True, gap=GapFindings())
    assert not v2.passed and v2.blocked_reason == "khabri_already_published_no_gap"

    out = greenlit_feed([ld], {"lead-blocked": ctx})
    assert out == []
    assert ld.blocked_reason == "khabri_already_published_no_gap"


def test_high_score_never_overrides_a_gate():
    ld, ctx = _blocked_lead_and_context()
    ld.score = 999.0
    out = greenlit_feed([ld], {"lead-blocked": ctx})
    assert out == []  # the verdict, not the score, decides admission


def test_negative_test_still_refuses_after_reevaluation():
    ld, ctx = _blocked_lead_and_context()
    assert not admit_lead(ld, ctx).passed
    # "reload": fresh context object, same facts -> still refused
    ctx2 = GateContext(
        has_primary_receipt=True,
        receipt_kinds=["video"],
        khabri_published=True,
        gap=GapFindings(),
        packet_count=3,
        platform_count=2,
    )
    assert not admit_lead(ld, ctx2).passed
    assert greenlit_feed([ld], {"lead-blocked": ctx2}) == []


def test_fixed_record_then_passes():
    ld, ctx = _blocked_lead_and_context()
    assert not admit_lead(ld, ctx).passed
    # the same story, but Gemini Web found an unanswered comment gap
    fixed = GateContext(
        has_primary_receipt=True,
        receipt_kinds=["video"],
        khabri_published=True,
        gap=GapFindings(
            unanswered_comment_gap=True, gap_phrases=["proof?"]
        ),
        packet_count=3,
        platform_count=2,
    )
    assert admit_lead(ld, fixed).passed
    assert ld.blocked_reason == ""
    assert greenlit_feed([ld], {"lead-blocked": fixed}) == [ld]


def test_quarantine_refused_on_every_entry_point():
    ld = lead("lead-q")
    ctx = GateContext(has_primary_receipt=False, receipt_kinds=[])
    packets = [
        pkt(
            "p1",
            "heated comment thread",
            ["CreatorAlpha"],
            kind="comment_thread",
            platform="x",
        )
    ]
    cluster = Cluster(cluster_id="cluster-001", packet_ids=["p1"])
    v1 = admit_lead(ld, ctx)
    assert not v1.passed and v1.blocked_reason == "no_primary_receipt_quarantine"
    assert ld.status == "quarantined"
    v2 = admit_cluster(cluster, packets)
    assert not v2.passed and v2.blocked_reason == "no_primary_receipt_quarantine"
    assert greenlit_feed([ld], {"lead-q": ctx}) == []
    assert ld.status == "quarantined"


def test_fixtures_use_no_real_data():
    # throwaway records only: fictional handles, reserved example.test URLs
    p = pkt("p1", "text", ["CreatorAlpha"])
    assert "example.test" in p.source_url
    assert p.creator_handle == "CreatorAlpha"
    assert not any(ch.isdigit() for ch in p.creator_handle.replace("Alpha", ""))
