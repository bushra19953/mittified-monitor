"""Tests for the 48-hour auto-expiry rule (task 90)."""

from __future__ import annotations

from s09_triage import expiry as exp_mod
from s09_triage import queue as queue_mod


def _setup(data_dir, now):
    leads = queue_mod.load_leads(data_dir)
    packets = queue_mod.load_packets(data_dir)
    return leads, packets


def test_old_flat_lead_expires(data_dir, now):
    leads, packets = _setup(data_dir, now)
    assert exp_mod.is_expired(leads["lead-006"], packets, set(), now) is True
    assert "lead-006" in exp_mod.expired_leads(
        list(leads.values()), packets, set(), now
    )


def test_old_lead_with_fresh_twist_is_revived(data_dir, now):
    leads, packets = _setup(data_dir, now)
    # lead-007 was created 3 days ago, but pkt-007 landed 08:00 today.
    assert exp_mod.is_expired(leads["lead-007"], packets, set(), now) is False
    assert exp_mod.has_fresh_twist(leads["lead-007"], packets, now) is True


def test_young_lead_never_expires(data_dir, now):
    leads, packets = _setup(data_dir, now)
    for lead_id in ("lead-001", "lead-002", "lead-003"):
        assert exp_mod.is_expired(leads[lead_id], packets, set(), now) is False


def test_decided_lead_is_not_expired(data_dir, now):
    leads, packets = _setup(data_dir, now)
    assert (
        exp_mod.is_expired(leads["lead-006"], packets, {"lead-006"}, now) is False
    )


def test_unknown_age_never_expires(data_dir, now):
    from mittified_monitor.core.models import Lead

    leads, packets = _setup(data_dir, now)
    ageless = Lead(lead_id="no-age", entities=["@fixture_creator_f"], title="t")
    assert exp_mod.is_expired(ageless, packets, set(), now) is False


def test_packet_overlap_matching(data_dir, now):
    from mittified_monitor.core.models import AssetPacket, Lead

    lead = Lead(lead_id="l", entities=["@fixture_creator_a"], title="t")
    by_handle = AssetPacket(
        packet_id="p1", source_url="u", captured_at="2026-12-06T08:00:00+00:00",
        creator_handle="@fixture_creator_a", platform="x", kind="post",
    )
    by_text = AssetPacket(
        packet_id="p2", source_url="u", captured_at="2026-12-06T08:00:00+00:00",
        creator_handle="@someone_else", platform="x", kind="post",
        text="everyone is talking about @fixture_creator_a again",
    )
    unrelated = AssetPacket(
        packet_id="p3", source_url="u", captured_at="2026-12-06T08:00:00+00:00",
        creator_handle="@someone_else", platform="x", kind="post",
        text="unrelated fixture post",
    )
    assert exp_mod.packet_overlaps_lead(by_handle, lead) is True
    assert exp_mod.packet_overlaps_lead(by_text, lead) is True
    assert exp_mod.packet_overlaps_lead(unrelated, lead) is False


def test_parse_ts_tolerates_z_suffix_and_junk():
    assert exp_mod.parse_ts("2026-12-06T09:00:00Z") is not None
    assert exp_mod.parse_ts("2026-12-06T09:00:00+00:00") is not None
    assert exp_mod.parse_ts("not a date") is None
    assert exp_mod.parse_ts("") is None
    assert exp_mod.parse_ts(None) is None
