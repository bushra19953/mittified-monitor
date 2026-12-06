"""Regression tests: early-trend signals in scoring (deep layer).

The ordering the deep layer exists to prove, on fixture data only:
a correlated, accelerating story scores ABOVE an isolated clip with
the same base evidence; a muted feud and a repeat offender score BELOW
the same story clean. No network, no real handles.
"""

from mittified_monitor.core.models import AssetPacket
from s08_scoring.scoring import (
    EarlySignals,
    derive_early_signals,
    score_story,
)


def _packet(packet_id, text, handle, platform, captured, kind="post"):
    return AssetPacket(
        packet_id=packet_id,
        source_url=f"https://example.invalid/{packet_id}",
        captured_at=captured,
        creator_handle=handle,
        platform=platform,
        kind=kind,
        text=text,
        metrics={},
    )


def _receipt_packet(packet_id, handle, platform, captured):
    # A packet that classifies as a primary receipt: kind "clip" + URL
    # (evidence.py: a plain "post" + URL on YouTube is a rumor, not a
    # receipt — only clips and news posts with URLs count).
    return _packet(packet_id, "primary clip", handle, platform, captured,
                   kind="clip")


def _rumor_packet(packet_id, handle, platform, captured):
    # A packet with no URL: classifies as rumor, not a receipt.
    packet = _packet(packet_id, "rumor text", handle, platform, captured)
    packet.source_url = ""
    return packet


# --- ordering -----------------------------------------------------------------

def test_correlated_accelerating_story_beats_isolated_clip():
    # Same base evidence (1 receipt, 1 rumor -> SNR 1.0) on both sides.
    # The isolated clip: one YouTube packet pair, no velocity, no phase.
    isolated = [
        _receipt_packet("i1", "Creator A", "youtube", "2026-12-01T10:00:00+00:00"),
        _rumor_packet("i2", "Creator A", "youtube", "2026-12-01T10:05:00+00:00"),
    ]
    # The correlated story: receipt clip on YouTube, corroborating news
    # post, receipt clip on podcasts; velocity 4x with z 3; phase reaches
    # institutional (news packet) with >= 2 packets. Base SNR is 3.0
    # (3 receipts, 0 rumors), so the ordering is proven on TOP of a
    # stronger base — the bonuses must still widen the gap.
    correlated = [
        _receipt_packet("c1", "Creator A", "youtube", "2026-12-01T10:00:00+00:00"),
        _packet("c2", "news report", "Desk", "news", "2026-12-01T12:00:00+00:00"),
        _receipt_packet("c3", "Creator B", "podcasts", "2026-12-01T14:00:00+00:00"),
    ]
    early = EarlySignals(velocity_ratio=4.0, velocity_z=3.0,
                         surface_count=3, phase="institutional")
    isolated_score = score_story(isolated).final_score
    correlated_score = score_story(correlated, early=early).final_score
    assert correlated_score > isolated_score
    # Breakdown proves WHY: each bonus is itemised, none is hidden.
    breakdown = score_story(correlated, early=early)
    assert breakdown.correlation_bonus == 1.0   # 3 surfaces, capped
    assert breakdown.velocity_bonus == 1.0      # 0.5 * log2(4), capped
    assert breakdown.phase_bonus == 0.5         # institutional, >= 2 pkts
    assert breakdown.signal_to_noise == 3.0
    assert breakdown.final_score == 5.5  # SNR 3.0 + 1.0 + 1.0 + 0.5


def test_no_signal_scores_exactly_as_before():
    # Backward compatibility: no early signals -> the old arithmetic,
    # bit for bit. The deep layer never changes a score it was not given.
    packets = [
        _receipt_packet("a", "Creator A", "youtube", "2026-12-01T10:00:00+00:00"),
        _rumor_packet("b", "Creator A", "youtube", "2026-12-01T10:05:00+00:00"),
    ]
    assert score_story(packets).final_score == 1.0
    assert score_story(packets, early=EarlySignals()).final_score == 1.0


def test_flat_velocity_and_single_surface_earn_nothing():
    packets = [
        _receipt_packet("a", "Creator A", "youtube", "2026-12-01T10:00:00+00:00"),
        _rumor_packet("b", "Creator A", "youtube", "2026-12-01T10:05:00+00:00"),
    ]
    early = EarlySignals(velocity_ratio=1.1, velocity_z=0.4,
                         surface_count=1, phase="claim")
    breakdown = score_story(packets, early=early)
    assert breakdown.velocity_bonus == 0.0
    assert breakdown.correlation_bonus == 0.0
    assert breakdown.phase_bonus == 0.0
    assert breakdown.final_score == 1.0


def test_first_sighting_with_no_baseline_earns_no_velocity_bonus():
    # velocity_ratio None = no baseline (s03 "no_baseline"): a first
    # sighting is not evidence of acceleration, however many mentions.
    packets = [
        _receipt_packet("a", "Creator A", "youtube", "2026-12-01T10:00:00+00:00"),
        _rumor_packet("b", "Creator A", "youtube", "2026-12-01T10:05:00+00:00"),
    ]
    early = EarlySignals(velocity_ratio=None, velocity_z=None,
                         surface_count=2, phase="claim")
    breakdown = score_story(packets, early=early)
    assert breakdown.velocity_bonus == 0.0
    assert breakdown.correlation_bonus == 0.5  # 2 surfaces still counts
    assert breakdown.final_score == 1.5


def test_single_news_packet_earns_no_phase_bonus():
    # A lone news packet is "institutional" by the phase rule, but with
    # one packet there is no narrative that advanced — no bonus.
    packets = [_receipt_packet("a", "Desk", "news", "2026-12-01T10:00:00+00:00")]
    early = EarlySignals(phase="institutional", surface_count=1)
    breakdown = score_story(packets, early=early)
    assert breakdown.phase_bonus == 0.0


def test_counter_receipt_phase_earns_quarter():
    packets = [
        _receipt_packet("a", "Creator A", "youtube", "2026-12-01T10:00:00+00:00"),
        _receipt_packet("b", "Creator B", "youtube", "2026-12-01T11:00:00+00:00"),
    ]
    early = EarlySignals(phase="counter-receipt", surface_count=1)
    breakdown = score_story(packets, early=early)
    assert breakdown.phase_bonus == 0.25


# --- feud + credibility downranking --------------------------------------------

def test_muted_feud_scores_below_the_same_story_clean():
    packets = [
        _receipt_packet("c1", "Creator A", "youtube", "2026-12-01T10:00:00+00:00"),
        _rumor_packet("c2", "Creator B", "news", "2026-12-01T12:00:00+00:00"),
    ]
    clean = score_story(
        packets,
        early=EarlySignals(surface_count=2, phase="institutional"),
    )
    muted = score_story(
        packets,
        early=EarlySignals(surface_count=2, phase="institutional",
                           feud_muted=True, feud_reopened=False),
    )
    assert muted.feud_penalty_applied is True
    assert muted.final_score < clean.final_score
    assert muted.final_score == round(clean.final_score * 0.25, 3)


def test_new_proof_reopens_a_muted_feud():
    packets = [
        _receipt_packet("c1", "Creator A", "youtube", "2026-12-01T10:00:00+00:00"),
        _rumor_packet("c2", "Creator B", "news", "2026-12-01T12:00:00+00:00"),
    ]
    reopened = score_story(
        packets,
        early=EarlySignals(surface_count=2, phase="institutional",
                           feud_muted=True, feud_reopened=True),
    )
    clean = score_story(
        packets,
        early=EarlySignals(surface_count=2, phase="institutional"),
    )
    assert reopened.feud_penalty_applied is False
    assert reopened.final_score == clean.final_score


def test_repeat_offender_downranked_below_clean_creator():
    packets = [
        _receipt_packet("c1", "Creator A", "youtube", "2026-12-01T10:00:00+00:00"),
        _rumor_packet("c2", "Creator B", "news", "2026-12-01T12:00:00+00:00"),
    ]
    clean = score_story(
        packets, early=EarlySignals(surface_count=2, phase="institutional"))
    offender = score_story(
        packets,
        early=EarlySignals(surface_count=2, phase="institutional",
                           credibility_factor=0.5),
    )
    assert offender.final_score == round(clean.final_score * 0.5, 3)
    assert offender.credibility_factor == 0.5


def test_derive_early_signals_reads_surfaces_and_phase_from_packets():
    packets = [
        _receipt_packet("c1", "Creator A", "youtube", "2026-12-01T10:00:00+00:00"),
        _packet("c2", "FIR filed", "Desk", "news", "2026-12-01T12:00:00+00:00"),
    ]
    early = derive_early_signals(packets, velocity_ratio=3.0, velocity_z=2.5)
    assert early.surface_count == 2
    assert early.phase == "institutional"
    assert early.velocity_ratio == 3.0
    assert early.feud_muted is False
    assert early.credibility_factor == 1.0
