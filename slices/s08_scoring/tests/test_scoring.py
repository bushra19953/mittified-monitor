"""Tests: SNR scoring, TikTok penalty, friction reward (tasks 71, 74, 75)."""

from mittified_monitor.core.models import Lead

from s08_scoring.scoring import FrictionSignals, apply_to_lead, score_story, snr_band
from tests.helpers import clip, packet, rumor_post


def _story(receipts=2, rumors=4):
    packets = [clip(f"c{i}", url=f"https://example.invalid/c{i}") for i in range(receipts)]
    packets += [rumor_post(f"r{i}") for i in range(rumors)]
    return packets


def test_snr_is_receipts_over_rumors():
    b = score_story(_story(2, 4))
    assert b.receipts == 2 and b.rumors == 4
    assert b.signal_to_noise == 0.5
    assert b.final_score == 0.5
    assert snr_band(0.5) == "weak"


def test_snr_with_zero_rumors_uses_floor_of_one():
    b = score_story(_story(3, 0))
    assert b.signal_to_noise == 3.0
    assert snr_band(3.0) == "strong"


def test_snr_band_thresholds():
    assert snr_band(1.0) == "strong"
    assert snr_band(0.99) == "weak"
    assert snr_band(0.49) == "poor"


def test_tiktok_only_penalised():
    packets = [packet(f"t{i}", platform="tiktok", kind="clip",
                      url=f"https://example.invalid/t{i}") for i in range(2)]
    b = score_story(packets)
    assert b.tiktok_penalty_applied is True
    assert b.final_score == 1.0  # snr 2.0 (2 receipts / 1 floor) * 0.5


def test_tiktok_corroborated_elsewhere_not_penalised():
    # The corroborating packet must carry real evidence: a bare YouTube
    # post is a rumor repost, not corroboration (defect 4, task 74).
    packets = [packet("t1", platform="tiktok", kind="clip", url="https://example.invalid/t1"),
               packet("y1", platform="youtube", kind="post", text="same story here",
                      metrics={"evidence": "corroboration"})]
    b = score_story(packets)
    assert b.tiktok_penalty_applied is False
    assert b.final_score == 2.0  # snr 2.0, no penalty


def test_tiktok_plus_rumor_repost_penalised():
    # Defect 4 (task 74): a rumor repost on a second platform is not
    # corroboration — the penalty must still apply.
    packets = [packet(f"t{i}", platform="tiktok", kind="clip",
                      url=f"https://example.invalid/t{i}") for i in range(2)]
    packets.append(packet("x1", platform="x", kind="post", text="heard it too"))
    b = score_story(packets)
    assert b.tiktok_penalty_applied is True
    assert b.final_score == 1.0  # snr 2.0 (2 receipts / 1 rumor) * 0.5


def test_tiktok_plus_news_corroboration_not_penalised():
    packets = [packet(f"t{i}", platform="tiktok", kind="clip",
                      url=f"https://example.invalid/t{i}") for i in range(2)]
    packets.append(packet("n1", platform="news", kind="post",
                          url="https://example.invalid/n1"))
    b = score_story(packets)
    assert b.tiktok_penalty_applied is False
    assert b.final_score == 3.0  # snr 3.0, no penalty


def test_tiktok_plus_youtube_clip_not_penalised():
    # A primary receipt on another platform is genuine corroboration too.
    packets = [packet(f"t{i}", platform="tiktok", kind="clip",
                      url=f"https://example.invalid/t{i}") for i in range(2)]
    packets.append(packet("y1", platform="youtube", kind="clip",
                          url="https://example.invalid/y1"))
    b = score_story(packets)
    assert b.tiktok_penalty_applied is False
    assert b.final_score == 3.0


def test_tiktok_self_marked_corroboration_still_penalised():
    # A TikTok packet marking itself evidence=corroboration is not
    # corroboration from outside TikTok.
    packets = [packet("t1", platform="tiktok", kind="clip",
                      url="https://example.invalid/t1",
                      metrics={"evidence": "corroboration"}),
               packet("t2", platform="tiktok", kind="clip",
                      url="https://example.invalid/t2")]
    b = score_story(packets)
    assert b.tiktok_penalty_applied is True
    assert b.final_score == 1.0  # snr 2.0 * 0.5


def test_friction_bonus_needs_two_sides():
    assert score_story(_story(), FrictionSignals(sides_active=1)).friction_bonus == 0.0
    b = score_story(_story(), FrictionSignals(sides_active=3, curiosity_gap=0.6))
    # sides: min(0.25*2, 0.5)=0.5 ; curiosity: min(0.5*0.6, 0.5)=0.3
    assert b.friction_bonus == 0.8
    assert b.final_score == 0.5 + 0.8


def test_friction_bonus_capped():
    b = score_story(_story(), FrictionSignals(sides_active=10, curiosity_gap=1.0))
    assert b.friction_bonus == 1.0  # 0.5 sides cap + 0.5 curiosity cap


def test_pr_stunt_downranked_only_with_zero_new_receipts():
    stunt = FrictionSignals(is_recycled_pr_stunt=True, new_receipts=0)
    b = score_story(_story(), stunt)
    assert b.pr_stunt_penalty_applied is True
    assert b.final_score == 0.5 * 0.4
    fresh = FrictionSignals(is_recycled_pr_stunt=True, new_receipts=2)
    assert score_story(_story(), fresh).pr_stunt_penalty_applied is False


def test_apply_to_lead_writes_score_fields():
    lead = Lead(lead_id="l1", title="t")
    apply_to_lead(lead, _story(2, 4))
    assert lead.signal_to_noise == 0.5
    assert lead.score == 0.5


def test_score_clamped_to_max():
    packets = [clip(f"c{i}", url=f"https://example.invalid/c{i}") for i in range(30)]
    assert score_story(packets).final_score == 10.0
