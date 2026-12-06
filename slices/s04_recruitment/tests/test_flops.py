"""Tests for task 39 — flop cooldowns to weekly checks, spike override."""

from fixtures import NOW, ts
from recruitment.flops import record_flop, should_check_now, weekly_due
from recruitment.models import MultiPlatformSpike


def test_never_checked_flop_is_due():
    rec = record_flop("n1", flop_lead_id="lead-9", flop_at=ts(10))
    assert weekly_due(rec, NOW) is True
    assert should_check_now(rec, None, NOW) == (True, "weekly_cadence")


def test_checked_yesterday_is_in_cooldown():
    rec = record_flop("n1")
    rec.last_check_at = ts(1)
    assert weekly_due(rec, NOW) is False
    assert should_check_now(rec, None, NOW) == (False, "in_cooldown")


def test_checked_seven_days_ago_is_due_again():
    rec = record_flop("n1")
    rec.last_check_at = ts(7)
    assert weekly_due(rec, NOW) is True


def test_verified_multi_platform_spike_overrides_cooldown():
    rec = record_flop("n1")
    rec.last_check_at = ts(1)  # in cooldown
    spike = MultiPlatformSpike(
        node_id="n1", surfaces=["youtube", "instagram"], verified=True,
        detected_at=ts(0),
    )
    assert should_check_now(rec, spike, NOW) == (True, "verified_multi_platform_spike")


def test_unverified_spike_does_not_override():
    rec = record_flop("n1")
    rec.last_check_at = ts(1)
    spike = MultiPlatformSpike(
        node_id="n1", surfaces=["youtube", "instagram"], verified=False,
    )
    assert should_check_now(rec, spike, NOW) == (False, "in_cooldown")


def test_single_surface_spike_does_not_override():
    rec = record_flop("n1")
    rec.last_check_at = ts(1)
    spike = MultiPlatformSpike(
        node_id="n1", surfaces=["youtube"], verified=True,
    )
    assert should_check_now(rec, spike, NOW) == (False, "in_cooldown")


def test_spike_for_another_entity_does_not_override():
    rec = record_flop("n1")
    rec.last_check_at = ts(1)
    spike = MultiPlatformSpike(
        node_id="n2", surfaces=["youtube", "instagram"], verified=True,
    )
    assert should_check_now(rec, spike, NOW) == (False, "in_cooldown")


def test_custom_cooldown_days_respected():
    rec = record_flop("n1", cooldown_days=14)
    rec.last_check_at = ts(10)
    assert weekly_due(rec, NOW) is False
    rec.last_check_at = ts(14)
    assert weekly_due(rec, NOW) is True
