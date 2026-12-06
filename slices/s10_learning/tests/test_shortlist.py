"""Tests: task 92 ranked shortlist. Fixture leads only, no network."""

from mittified_monitor.core.models import Lead
from s10_learning.shortlist import build_shortlist, is_ready_to_cut, not_ready_reason


def _lead(lead_id, score=10.0, snr=2.0, platforms=("youtube",),
          receipt="https://example.invalid/r", status="new",
          blocked="", missing=()):
    return Lead(lead_id=lead_id, title="t", platforms=list(platforms),
                earliest_receipt_url=receipt, score=score,
                signal_to_noise=snr, status=status,
                blocked_reason=blocked, missing_evidence=list(missing))


def test_ready_lead_passes():
    assert is_ready_to_cut(_lead("A"))


def test_no_receipt_not_ready():
    lead = _lead("A", receipt="")
    assert not_ready_reason(lead) == "no primary receipt"
    assert not is_ready_to_cut(lead)


def test_blocked_and_quarantined_excluded_with_reason():
    assert "blocked" in not_ready_reason(_lead("A", blocked="no corroboration"))
    assert "quarantined" in not_ready_reason(_lead("A", status="quarantined"))


def test_missing_evidence_and_low_snr_excluded():
    assert "missing evidence" in not_ready_reason(_lead("A", missing=["clip"]))
    assert "signal-to-noise" in not_ready_reason(_lead("A", snr=0.5))


def test_rank_multi_surface_first_then_score():
    low = _lead("low", score=50.0, platforms=["youtube"])
    high = _lead("high", score=5.0, platforms=["youtube", "x", "news"])
    shortlist, _ = build_shortlist([low, high])
    assert [l.lead_id for l in shortlist] == ["high", "low"]


def test_cap_and_excluded_reasons():
    leads = [_lead(f"L{i}", score=float(i)) for i in range(1, 6)]
    shortlist, excluded = build_shortlist(leads, cap=2)
    assert [l.lead_id for l in shortlist] == ["L5", "L4"]
    assert ("L1", "over cap (2)") in excluded
    assert len(excluded) == 3


def test_covered_and_killed_never_shortlisted():
    leads = [_lead("C", status="covered"), _lead("K", status="killed")]
    shortlist, excluded = build_shortlist(leads)
    assert shortlist == []
    assert len(excluded) == 2
