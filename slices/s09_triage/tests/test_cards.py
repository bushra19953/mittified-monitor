"""Tests for the 3-line reality check + lead packaging (tasks 85, 86)."""

from __future__ import annotations

from s09_triage import cards as cards_mod
from s09_triage import queue as queue_mod


def _lead(data_dir, lead_id):
    return queue_mod.load_leads(data_dir)[lead_id]


def test_reality_check_is_three_short_lines(data_dir):
    lead = _lead(data_dir, "lead-001")
    packets = queue_mod.load_packets(data_dir)
    package = cards_mod.package_lead(lead, packets)
    line1, line2, line3 = cards_mod.reality_check(lead, package.primary)
    assert all(isinstance(line, str) and line for line in (line1, line2, line3))
    assert all(len(line) <= cards_mod.MAX_LINE_CHARS for line in (line1, line2, line3))
    assert len(line1) + len(line2) + len(line3) <= cards_mod.MAX_CARD_CHARS
    assert "@fixture_creator_a" in line1 and "@fixture_creator_b" in line1
    assert "Receipt:" in line2
    assert "example.invalid" in line2
    assert "outrage" in line3
    assert "82" in line3


def test_reality_check_flags_missing_evidence(data_dir):
    lead = _lead(data_dir, "lead-002")
    line1, line2, line3 = cards_mod.reality_check(lead, None)
    # lead-002 has a receipt URL on the record itself, so line 2 uses it.
    assert "example.invalid" in line2

    lead_no_receipt = _lead(data_dir, "lead-007")
    lead_no_receipt.earliest_receipt_url = ""
    line1, line2, line3 = cards_mod.reality_check(lead_no_receipt, None)
    assert "[MISSING_EVIDENCE]" in line2


def test_package_primary_is_earliest_clip(data_dir):
    lead = _lead(data_dir, "lead-001")
    package = cards_mod.package_lead(lead, queue_mod.load_packets(data_dir))
    assert package.primary is not None
    assert package.primary.packet_id == "pkt-001"  # earliest clip/post
    assert package.missing_evidence is False


def test_package_comments_ranked_by_heat(data_dir):
    lead = _lead(data_dir, "lead-001")
    package = cards_mod.package_lead(lead, queue_mod.load_packets(data_dir))
    assert [c.packet_id for c in package.comments] == ["pkt-002", "pkt-003"]
    assert package.comments[0].metrics["heat"] == 9


def test_package_prior_mentions_are_older_matching_packets(data_dir):
    lead = _lead(data_dir, "lead-001")
    package = cards_mod.package_lead(lead, queue_mod.load_packets(data_dir))
    ids = [p.packet_id for p in package.prior_mentions]
    assert ids == ["pkt-006"]  # older caption; primary excluded, comments separate
    assert package.prior_mentions[0].kind == "caption"


def test_package_without_primary_flags_missing_evidence(data_dir):
    lead = _lead(data_dir, "lead-006")  # no packets at all
    package = cards_mod.package_lead(lead, queue_mod.load_packets(data_dir))
    assert package.primary is None
    assert package.missing_evidence is True
    assert package.comments == []
