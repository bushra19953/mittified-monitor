"""Tests for tasks 32-33 — lead recruitment + collision recruitment."""

from fixtures import NOW, ts, verified_lead, node
from mittified_monitor.core.models import Lead

from recruitment.models import CollisionEvent
from recruitment.recruitment import (
    detect_collision,
    is_verified_lead,
    recruit_from_lead,
    recruitment_blocked_reason,
)


def test_verified_lead_rule():
    assert is_verified_lead(verified_lead()) is True


def test_unverified_blocked_lead_recruits_nobody():
    lead = verified_lead()
    lead.blocked_reason = "quarantined:no_receipt"
    assert is_verified_lead(lead) is False
    assert recruit_from_lead(lead, [{"handle": "@fixture_new", "role": "editor"}]) == []
    assert recruitment_blocked_reason(lead) == "lead_blocked:quarantined:no_receipt"


def test_unverified_lead_without_receipt_recruits_nobody():
    lead = verified_lead()
    lead.earliest_receipt_url = ""
    assert is_verified_lead(lead) is False
    assert recruitment_blocked_reason(lead) == "lead_missing_earliest_receipt"


def test_unverified_killed_lead_recruits_nobody():
    lead = verified_lead()
    lead.status = "killed"
    assert recruitment_blocked_reason(lead) == "lead_status_not_recruitable:killed"


def test_recruit_tagged_roles_from_verified_lead():
    lead = verified_lead(entities=[])
    people = [
        {"handle": "@Fixture_Editor", "role": "editor", "evidence_url": "https://example.invalid/e1"},
        {"handle": "fixture_guest", "role": "podcast_guest"},
        {"handle": "fixture_host", "role": "co_host"},
        {"handle": "fixture_rival", "role": "rival_responder"},
    ]
    cands = recruit_from_lead(lead, people, now=ts(0))
    assert [c.role for c in cands] == [
        "editor",
        "podcast_guest",
        "co_host",
        "rival_responder",
    ]
    assert all(c.source == "verified_lead" for c in cands)
    assert cands[0].handle == "fixture_editor"  # normalised
    assert cands[0].evidence_url == "https://example.invalid/e1"


def test_unknown_role_kept_as_tagged_not_dropped():
    lead = verified_lead(entities=[])
    cands = recruit_from_lead(lead, [{"handle": "fixture_xyz", "role": "cameraperson"}])
    assert len(cands) == 1
    assert cands[0].role == "tagged"


def test_lead_entities_recruited_as_mentioned_and_deduped():
    lead = verified_lead(entities=["fixture_alpha", "Fixture_Beta", "fixture_alpha"])
    cands = recruit_from_lead(lead, [{"handle": "@fixture_alpha", "role": "editor"}])
    handles = [c.handle for c in cands]
    assert handles == ["fixture_alpha", "fixture_beta"]
    assert cands[0].role == "editor"  # tagged wins over mentioned
    assert cands[1].role == "mentioned"


def test_known_nodes_not_re_recruited():
    lead = verified_lead(entities=["fixture_alpha"])
    cands = recruit_from_lead(lead, [], known_handles=("fixture_alpha",))
    assert cands == []


def test_collision_recruits_small_creator_urgent():
    big = node("big_01", "Big Fixture", subscribers=500_000, state="active")
    event = CollisionEvent(
        small_handle="@fixture_small",
        big_handle="Big Fixture",
        kind="callout",
        evidence_url="https://example.invalid/callout",
        detected_at=ts(0),
    )
    cand = detect_collision(event, [big], now=ts(0))
    assert cand is not None
    assert cand.source == "collision"
    assert cand.priority == "urgent"
    assert cand.handle == "fixture_small"
    assert cand.evidence_url == "https://example.invalid/callout"


def test_collision_kinds_all_recruit():
    big = node("big_01", "Big Fixture", subscribers=500_000, state="active")
    for kind in ("callout", "podcast_clip", "legal_notice"):
        event = CollisionEvent("fixture_small", "big_01", kind)
        assert detect_collision(event, [big]) is not None


def test_collision_unknown_kind_ignored():
    big = node("big_01", "Big Fixture", subscribers=500_000, state="active")
    event = CollisionEvent("fixture_small", "big_01", "friendly_collab")
    assert detect_collision(event, [big]) is None


def test_collision_no_big_name_no_recruitment():
    small = node("small_01", "Small Fixture", subscribers=5_000, state="cold")
    event = CollisionEvent("fixture_tiny", "small_01", "callout")
    assert detect_collision(event, [small]) is None


def test_collision_both_big_names_is_a_feud_not_recruitment():
    big_a = node("big_a", "Big A", subscribers=900_000, state="active")
    big_b = node("big_b", "Big B", subscribers=800_000, state="active")
    event = CollisionEvent("big_b", "big_a", "callout")
    assert detect_collision(event, [big_a, big_b]) is None


def test_collision_unknown_small_creator_recruited():
    big = node("big_01", "Big Fixture", subscribers=300_000, state="active")
    event = CollisionEvent("fixture_nobody", "big_01", "legal_notice")
    cand = detect_collision(event, [big])
    assert cand is not None
    assert cand.subscribers == 0


# --- task 33: collision signal off a packet -----------------------------------

def test_collision_event_from_callout_text():
    from recruitment.recruitment import collision_event_from_packet

    packet = {
        "creator_handle": "small_fixture",
        "platform": "youtube",
        "source_url": "https://example.invalid/v1",
        "captured_at": "2026-12-06T08:00:00+00:00",
        "text": "CALLOUT: @big_fixture you cannot hide this",
        "metrics": {},
    }
    event = collision_event_from_packet(packet)
    assert event is not None
    assert event.small_handle == "small_fixture"
    assert event.big_handle == "@big_fixture"
    assert event.kind == "callout"


def test_collision_event_from_structured_metrics():
    from recruitment.recruitment import collision_event_from_packet

    packet = {
        "creator_handle": "small_fixture",
        "platform": "x",
        "source_url": "https://example.invalid/v1",
        "captured_at": "2026-12-06T08:00:00+00:00",
        "text": "New clip",
        "metrics": {"collision": {
            "small_handle": "small_fixture",
            "big_handle": "big_fixture", "kind": "legal_notice"}},
    }
    event = collision_event_from_packet(packet)
    assert event is not None and event.kind == "legal_notice"
    assert event.big_handle == "big_fixture"


def test_collision_event_ignores_plain_posts():
    from recruitment.recruitment import collision_event_from_packet

    packet = {"creator_handle": "plain_fixture", "platform": "youtube",
              "source_url": "https://example.invalid/v1",
              "captured_at": "2026-12-06T08:00:00+00:00",
              "text": "Great chat with @big_fixture today", "metrics": {}}
    assert collision_event_from_packet(packet) is None
