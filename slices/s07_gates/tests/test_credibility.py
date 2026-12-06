"""Tests for credibility.py (SOP task 67). Ledger is tmp_path-backed."""

from s07_gates.credibility import CredibilityLedger


def test_fresh_entity_full_factor(tmp_path):
    ledger = CredibilityLedger(base=str(tmp_path))
    # fresh ledger on an empty dir: no records at all
    assert ledger.downrank_factor("CreatorAlpha") == 1.0
    assert not ledger.is_repeat_offender("CreatorAlpha")


def test_one_staged_prank_halves(tmp_path):
    ledger = CredibilityLedger(base=str(tmp_path))
    ledger.record_outcome("CreatorAlpha", "staged_prank", ended_in="thumbnail_reveal")
    assert ledger.downrank_factor("CreatorAlpha") == 0.5


def test_repeat_offender_halves_each_time(tmp_path):
    ledger = CredibilityLedger(base=str(tmp_path))
    for _ in range(3):
        ledger.record_outcome("CreatorAlpha", "staged_prank", ended_in="promo")
    assert ledger.downrank_factor("CreatorAlpha") == 0.125
    assert ledger.is_repeat_offender("CreatorAlpha")
    assert not ledger.is_repeat_offender("CreatorAlpha", threshold=4)


def test_downrank_floor(tmp_path):
    ledger = CredibilityLedger(base=str(tmp_path))
    for _ in range(10):
        ledger.record_outcome("CreatorAlpha", "staged_prank", ended_in="music_drop")
    assert ledger.downrank_factor("CreatorAlpha") == 0.10


def test_genuine_outcome_buys_back(tmp_path):
    ledger = CredibilityLedger(base=str(tmp_path))
    ledger.record_outcome("CreatorAlpha", "staged_prank", ended_in="promo")
    ledger.record_outcome("CreatorAlpha", "staged_prank", ended_in="promo")
    ledger.record_outcome("CreatorAlpha", "genuine", ended_in="verified_event")
    assert ledger.downrank_factor("CreatorAlpha") == 0.5
    assert not ledger.is_repeat_offender("CreatorAlpha")


def test_invalid_outcome_rejected(tmp_path):
    ledger = CredibilityLedger(base=str(tmp_path))
    try:
        ledger.record_outcome("CreatorAlpha", "maybe")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for unknown outcome")


def test_counts_and_persistence(tmp_path):
    ledger = CredibilityLedger(base=str(tmp_path))
    ledger.record_outcome("CreatorAlpha", "staged_prank", ended_in="promo")
    ledger.record_outcome("CreatorAlpha", "genuine")
    assert ledger.counts("CreatorAlpha") == (1, 1)
    # a second instance on the same base sees the same records
    ledger2 = CredibilityLedger(base=str(tmp_path))
    assert ledger2.counts("CreatorAlpha") == (1, 1)


def test_entity_spelling_variants_share_counts(tmp_path):
    ledger = CredibilityLedger(base=str(tmp_path))
    ledger.record_outcome("Creator Alpha", "staged_prank", ended_in="promo")
    assert ledger.counts("creatoralpha") == (1, 0)
    assert ledger.downrank_factor("Creator Alpha Official") == 0.5


def test_apply_to_score_uses_worst_offender(tmp_path):
    ledger = CredibilityLedger(base=str(tmp_path))
    ledger.record_outcome("CreatorAlpha", "staged_prank", ended_in="promo")
    ledger.record_outcome("CreatorBeta", "staged_prank", ended_in="promo")
    ledger.record_outcome("CreatorBeta", "staged_prank", ended_in="promo")
    adjusted, detail = ledger.apply_to_score(["CreatorAlpha", "CreatorBeta"], 80.0)
    assert adjusted == 20.0  # worst factor 0.25
    assert detail == {"creatoralpha": 0.5, "creatorbeta": 0.25}


def test_apply_to_score_clean_entities_unchanged(tmp_path):
    ledger = CredibilityLedger(base=str(tmp_path))
    adjusted, detail = ledger.apply_to_score(["CreatorAlpha"], 80.0)
    assert adjusted == 80.0
    assert detail == {}
