"""Tests: task 92 ranked shortlist. Fixture leads only, no network."""

from mittified_monitor.core.models import AssetPacket, Lead
from s10_learning.shortlist import build_shortlist, is_ready_to_cut, not_ready_reason


def _podcast(pid, url="https://example.invalid/ep1"):
    return AssetPacket(
        packet_id=pid, source_url=url,
        captured_at="2026-12-01T10:00:00+00:00",
        creator_handle="creator_alpha", platform="podcasts",
        kind="podcast", text="", metrics={},
    )


def _clip(pid):
    return AssetPacket(
        packet_id=pid, source_url="https://example.invalid/clip1",
        captured_at="2026-12-01T10:00:00+00:00",
        creator_handle="creator_alpha", platform="youtube",
        kind="clip", text="", metrics={},
    )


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


def test_decision1_news_report_waives_missing_primary_video():
    """DECISION 1 (Bushra, 2026-12-06): a lead carrying a news report
    (no news_report flag) is ready despite a missing primary video."""
    lead = _lead("A", missing=["[MISSING_EVIDENCE] primary_video"])
    assert not_ready_reason(lead) == ""
    assert is_ready_to_cut(lead)


def test_decision1_news_report_waives_missing_screenshot():
    """DECISION 1 (extended 2026-12-06): a lead carrying a news report
    (no news_report flag) is ready despite a missing primary video
    AND a missing screenshot."""
    lead = _lead("A", missing=["[MISSING_EVIDENCE] primary_video",
                               "[MISSING_EVIDENCE] screenshot"])
    assert not_ready_reason(lead) == ""
    assert is_ready_to_cut(lead)


def test_decision1_no_news_report_keeps_screenshot_blocking():
    """Without a news report, a missing screenshot still blocks."""
    lead = _lead("A", missing=["[MISSING_EVIDENCE] primary_video",
                               "[MISSING_EVIDENCE] screenshot",
                               "[MISSING_EVIDENCE] news_report"])
    assert "screenshot" in not_ready_reason(lead)
    assert not is_ready_to_cut(lead)


def test_decision2_podcast_primary_admits_podcast_only_lead():
    """DECISION 2 (2026-12-06): a podcast-only lead — all three
    flags stamped, positive score, SNR >= 1 — is ready once its
    packets are passed: the podcast primary receipt satisfies the
    evidence gate the way a news report does."""
    lead = _lead("P", score=2.0, snr=2.0, missing=[
        "[MISSING_EVIDENCE] primary_video",
        "[MISSING_EVIDENCE] screenshot",
        "[MISSING_EVIDENCE] news_report"])
    packets = [_podcast("e1"), _podcast("e2")]
    assert not_ready_reason(lead, packets) == ""
    assert is_ready_to_cut(lead, packets)
    shortlist, _ = build_shortlist([lead], packets_by_lead={"P": packets})
    assert [l.lead_id for l in shortlist] == ["P"]


def test_decision2_podcast_only_lead_blocked_without_packets():
    """Without its packets the gate cannot see the audio receipt and
    falls back to the flags-only reading — the podcast-only lead
    stays out of the queue."""
    lead = _lead("P", score=2.0, snr=2.0, missing=[
        "[MISSING_EVIDENCE] primary_video",
        "[MISSING_EVIDENCE] screenshot",
        "[MISSING_EVIDENCE] news_report"])
    assert "missing evidence" in not_ready_reason(lead)
    assert not is_ready_to_cut(lead)
    shortlist, excluded = build_shortlist([lead])
    assert shortlist == []
    assert excluded == [("P", "missing evidence: "
                          "[MISSING_EVIDENCE] primary_video, "
                          "[MISSING_EVIDENCE] screenshot, "
                          "[MISSING_EVIDENCE] news_report")]


def test_decision2_podcast_without_url_admits_nothing():
    """A podcast WITHOUT a URL grants no receipt, so the lead stays
    blocked even with its packets passed."""
    lead = _lead("P", score=2.0, snr=2.0, missing=[
        "[MISSING_EVIDENCE] primary_video",
        "[MISSING_EVIDENCE] screenshot",
        "[MISSING_EVIDENCE] news_report"])
    assert "missing evidence" in not_ready_reason(
        lead, [_podcast("e1", url="")])
    assert not is_ready_to_cut(lead, [_podcast("e1", url="")])


def test_decision2_clip_only_lead_still_blocked_for_screenshot_and_news():
    """A clip-only lead is not admitted by Decision 2: a video receipt
    satisfies primary_video by its presence, but the genuinely missing
    screenshot and news report still block."""
    lead = _lead("C", score=2.0, snr=2.0, missing=[
        "[MISSING_EVIDENCE] screenshot",
        "[MISSING_EVIDENCE] news_report"])
    assert "missing evidence" in not_ready_reason(lead, [_clip("c1")])
    assert not is_ready_to_cut(lead, [_clip("c1")])


def test_decision1_no_news_report_keeps_primary_video_blocking():
    """Without a news report, a missing primary video still blocks."""
    lead = _lead("A", missing=["[MISSING_EVIDENCE] primary_video",
                               "[MISSING_EVIDENCE] news_report"])
    assert "primary_video" in not_ready_reason(lead)
    assert not is_ready_to_cut(lead)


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
