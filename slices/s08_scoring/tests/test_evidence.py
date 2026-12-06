"""Tests: evidence classification + [MISSING_EVIDENCE] flags (task 80)."""

from mittified_monitor.core.models import Lead

from s08_scoring.evidence import (
    MISSING_EVIDENCE_PREFIX,
    blocking_missing_evidence,
    classify_packet_evidence,
    evidence_counts,
    flag_missing_evidence,
    missing_receipt_types,
)
from tests.helpers import clip, packet, reel, rumor_post


def test_clip_with_url_is_primary():
    assert classify_packet_evidence(clip("p1")) == "primary"


def test_reel_with_url_is_primary_like_a_clip():
    """FIX 1: a reel with a source URL is a primary receipt, not ignored."""
    assert classify_packet_evidence(reel("p1")) == "primary"


def test_reel_without_url_grants_no_receipt():
    assert classify_packet_evidence(reel("p1", url="")) == "ignored"


def test_explicit_evidence_markers_win():
    assert classify_packet_evidence(packet("p1", metrics={"evidence": "screenshot"})) == "primary"
    assert classify_packet_evidence(packet("p1", metrics={"evidence": "corroboration"})) == "corroboration"
    assert classify_packet_evidence(packet("p1", metrics={"evidence": "rumor"})) == "rumor"


def test_news_post_is_corroboration():
    p = packet("p1", platform="news", kind="post", url="https://example.invalid/news1")
    assert classify_packet_evidence(p) == "corroboration"


def test_plain_post_is_rumor():
    assert classify_packet_evidence(rumor_post("p1")) == "rumor"


def test_count_snapshot_is_ignored():
    assert classify_packet_evidence(packet("p1", kind="count_snapshot")) == "ignored"


def test_evidence_counts():
    packets = [clip("c1"), clip("c2"),
               packet("n1", platform="news", kind="post", url="https://example.invalid/n"),
               rumor_post("r1"), rumor_post("r2"), rumor_post("r3"),
               packet("s1", kind="count_snapshot")]
    counts = evidence_counts(packets)
    assert counts == {"primary": 2, "corroboration": 1, "rumor": 3, "ignored": 1, "receipts": 3}


def test_evidence_counts_reel_is_a_receipt():
    """FIX 1: reels count in receipts, same as clips."""
    counts = evidence_counts([reel("r1"), clip("c1"), rumor_post("r1")])
    assert counts == {"primary": 2, "corroboration": 0, "rumor": 1, "ignored": 0, "receipts": 2}


def test_missing_receipt_types_empty():
    assert missing_receipt_types([]) == ["primary_video", "screenshot", "news_report"]


def test_missing_receipt_types_reel_supplies_primary_video():
    """FIX 1: a reel-only packet set is not missing its primary video."""
    assert missing_receipt_types([reel("r1")]) == ["screenshot", "news_report"]


def test_missing_receipt_types_complete():
    packets = [
        clip("c1"),
        packet("s1", metrics={"evidence": "screenshot"}),
        packet("n1", platform="news", kind="post", url="https://example.invalid/n"),
    ]
    assert missing_receipt_types(packets) == []


def test_flag_missing_evidence_stamps_explicit_flags():
    lead = Lead(lead_id="l1", title="t")
    flag_missing_evidence(lead, [rumor_post("r1")])
    assert lead.missing_evidence == [
        f"{MISSING_EVIDENCE_PREFIX} news_report",
        f"{MISSING_EVIDENCE_PREFIX} primary_video",
        f"{MISSING_EVIDENCE_PREFIX} screenshot",
    ]  # sorted alphabetically by flag_missing_evidence


def test_flag_missing_evidence_dedupes_and_keeps_existing():
    lead = Lead(lead_id="l1", title="t",
                missing_evidence=[f"{MISSING_EVIDENCE_PREFIX} screenshot"])
    flag_missing_evidence(lead, [rumor_post("r1")])
    flag_missing_evidence(lead, [rumor_post("r1")])
    assert lead.missing_evidence.count(f"{MISSING_EVIDENCE_PREFIX} screenshot") == 1
    assert len(lead.missing_evidence) == 3


def test_blocking_missing_evidence_news_report_waives_primary_video():
    """DECISION 1 (2026-12-06): a news report satisfies the evidence
    gate for the missing primary video — the video flag drops out."""
    missing = [f"{MISSING_EVIDENCE_PREFIX} primary_video"]
    assert blocking_missing_evidence(missing) == []


def test_blocking_missing_evidence_screenshot_still_blocks():
    """DECISION 1 waives primary_video ONLY: a missing screenshot still
    blocks, even when a news report is present."""
    missing = [f"{MISSING_EVIDENCE_PREFIX} primary_video",
               f"{MISSING_EVIDENCE_PREFIX} screenshot"]
    assert blocking_missing_evidence(missing) == [
        f"{MISSING_EVIDENCE_PREFIX} screenshot"]


def test_blocking_missing_evidence_no_news_keeps_primary_video():
    """Without a news report (news_report flag present), the missing
    primary video still blocks."""
    missing = [f"{MISSING_EVIDENCE_PREFIX} primary_video",
               f"{MISSING_EVIDENCE_PREFIX} news_report"]
    assert blocking_missing_evidence(missing) == missing


def test_blocking_missing_evidence_empty_and_none():
    assert blocking_missing_evidence([]) == []
    assert blocking_missing_evidence(None) == []
