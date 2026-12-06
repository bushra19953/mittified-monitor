"""Tests: feud fingerprinting + mute registry (task 76)."""

import pytest

from mittified_monitor.core.store import JsonlStore
from s08_scoring.feuds import FeudRegistry, feud_fingerprint
from tests.helpers import clip, packet, rumor_post


def test_fingerprint_is_order_independent_and_stable():
    a = feud_fingerprint("Creator Alpha", "creator_beta", "2026-12-01T10:00:00+00:00")
    b = feud_fingerprint("creator_beta", "Creator Alpha", "2026-12-01T18:30:00+00:00")
    assert a == b
    assert len(a) == 16


def test_fingerprint_changes_in_new_window():
    a = feud_fingerprint("creator_alpha", "creator_beta", "2026-12-01T10:00:00+00:00")
    b = feud_fingerprint("creator_alpha", "creator_beta", "2026-12-09T10:00:00+00:00")
    assert a != b


def test_fingerprint_merges_handle_and_display_names():
    # Task 76 gap: spelling/style variants of the same pair are one feud.
    a = feud_fingerprint("Ducky Bhai", "Creator Alpha", "2026-12-01T10:00:00+00:00")
    b = feud_fingerprint("ducky bhai official", "creator_alpha", "2026-12-01T18:30:00+00:00")
    assert a == b
    c = feud_fingerprint("ducky_bhai", "creator alpha", "2026-12-01T10:00:00+00:00")
    assert a == c
    d = feud_fingerprint("Ducky Bhai", "Creator Beta", "2026-12-01T10:00:00+00:00")
    assert a != d  # a genuinely different pair is still a different feud


def test_rejected_and_covered_mute_watching_does_not():
    reg = FeudRegistry()
    fp = feud_fingerprint("creator_alpha", "creator_beta", "2026-12-01T10:00:00+00:00")
    assert reg.is_muted(fp) is False
    reg.register_outcome(fp, "rejected", entities=("creator_alpha", "creator_beta"))
    assert reg.is_muted(fp) is True
    reg.register_outcome(fp, "watching")
    assert reg.is_muted(fp) is False


def test_unknown_outcome_rejected():
    reg = FeudRegistry()
    with pytest.raises(ValueError):
        reg.register_outcome("fp", "ignored")


def _muted_registry():
    reg = FeudRegistry()
    fp = feud_fingerprint("creator_alpha", "creator_beta", "2026-12-01T10:00:00+00:00")
    reg.register_outcome(fp, "covered", entities=("creator_alpha", "creator_beta"))
    return reg, fp


def test_rumor_does_not_reopen_muted_feud():
    reg, fp = _muted_registry()
    assert reg.new_proof_warrants_reopen(fp, rumor_post("r1")) is False


def test_new_primary_receipt_reopens():
    reg, fp = _muted_registry()
    proof = clip("proof1", handle="creator_alpha", url="https://example.invalid/new-proof")
    assert reg.new_proof_warrants_reopen(fp, proof) is True


def test_same_url_cannot_reopen_twice():
    reg, fp = _muted_registry()
    proof = clip("proof1", handle="creator_alpha", url="https://example.invalid/new-proof")
    assert reg.new_proof_warrants_reopen(fp, proof) is True
    reg.record_proof(fp, proof)
    assert reg.new_proof_warrants_reopen(fp, proof) is False


def test_direct_reply_reopens():
    reg, fp = _muted_registry()
    reply = packet("r1", handle="creator_beta", kind="post", text="my reply",
                   metrics={"reply_to": "p-claim"})
    assert reg.new_proof_warrants_reopen(fp, reply) is True


def test_direct_reply_from_handle_reopens_display_name_feud():
    # Task 76 gap: a reply arriving under a handle-style name reopens a
    # feud registered under the display-style entity name.
    reg = FeudRegistry()
    fp = feud_fingerprint("Creator Alpha", "Creator Beta", "2026-12-01T10:00:00+00:00")
    reg.register_outcome(fp, "covered", entities=("Creator Alpha", "Creator Beta"))
    reply = packet("r1", handle="creator_beta", kind="post", text="my reply",
                   metrics={"reply_to": "p-claim"})
    assert reg.new_proof_warrants_reopen(fp, reply) is True
    # and the reverse: display-style reply handle, handle-style registry
    reg2 = FeudRegistry()
    fp2 = feud_fingerprint("creator_alpha", "creator_beta", "2026-12-01T10:00:00+00:00")
    reg2.register_outcome(fp2, "covered", entities=("creator_alpha", "creator_beta"))
    reply2 = packet("r2", handle="Creator Beta", kind="post", text="my reply",
                    metrics={"reply_to": "p-claim"})
    assert reg2.new_proof_warrants_reopen(fp2, reply2) is True


def test_reply_from_outsider_does_not_reopen():
    reg, fp = _muted_registry()
    reply = packet("r1", handle="creator_gamma", kind="post", text="my reply",
                   metrics={"reply_to": "p-claim"})
    assert reg.new_proof_warrants_reopen(fp, reply) is False


def test_registry_persists_via_jsonl(tmp_path):
    store = JsonlStore("feud_registry", base=str(tmp_path))
    reg = FeudRegistry(store=store)
    fp = feud_fingerprint("creator_alpha", "creator_beta", "2026-12-01T10:00:00+00:00")
    reg.register_outcome(fp, "rejected", entities=("creator_alpha", "creator_beta"))
    reg.record_proof(fp, clip("p1", url="https://example.invalid/seen"))
    reg2 = FeudRegistry(store=JsonlStore("feud_registry", base=str(tmp_path)))
    reg2.load()
    assert reg2.is_muted(fp) is True
    assert reg2.new_proof_warrants_reopen(
        fp, clip("p2", url="https://example.invalid/seen")) is False
    assert reg2.new_proof_warrants_reopen(
        fp, clip("p3", url="https://example.invalid/fresh")) is True
