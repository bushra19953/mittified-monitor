"""Tests: evidence classification + [MISSING_EVIDENCE] flags (task 80)."""

from mittified_monitor.core.models import Lead

from s08_scoring.evidence import (
    MISSING_EVIDENCE_PREFIX,
    blocking_missing_evidence,
    classify_packet_evidence,
    evidence_counts,
    flag_missing_evidence,
    has_primary_audio,
    missing_receipt_types,
)
from tests.helpers import clip, packet, podcast, reel, rumor_post


def test_clip_with_url_is_primary():
    assert classify_packet_evidence(clip("p1")) == "primary"


def test_reel_with_url_is_primary_like_a_clip():
    """FIX 1: a reel with a source URL is a primary receipt, not ignored."""
    assert classify_packet_evidence(reel("p1")) == "primary"


def test_reel_without_url_grants_no_receipt():
    assert classify_packet_evidence(reel("p1", url="")) == "ignored"


def test_podcast_with_url_is_primary():
    """FIX 1 (B1): a podcast episode with a source URL is an audio
    receipt — a primary receipt, matching the s07 task-70 audio
    receipt that admits podcast-only leads."""
    assert classify_packet_evidence(podcast("p1")) == "primary"


def test_podcast_without_url_grants_no_receipt():
    """A podcast WITHOUT a URL grants no receipt — same rule as clips
    and reels, and the same rule the gates apply (gates.py:367)."""
    assert classify_packet_evidence(podcast("p1", url="")) == "ignored"


def test_podcast_is_not_a_primary_video():
    """Audio is not video: a podcast-only packet set is still missing
    its primary_video receipt (only screenshot/news_report are
    satisfied by other receipts)."""
    assert missing_receipt_types([podcast("p1")]) == [
        "primary_video", "screenshot", "news_report"]


def test_evidence_counts_podcast_is_a_receipt():
    """FIX 1 (B1): each podcast packet with a URL counts as one
    receipt, per-packet like news — so a 3-episode podcast-only lead
    scores receipts=3, SNR 3.0."""
    counts = evidence_counts([podcast("e1"), podcast("e2"), podcast("e3")])
    assert counts == {"primary": 3, "corroboration": 0, "rumor": 0,
                      "ignored": 0, "receipts": 3}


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


def test_blocking_missing_evidence_news_report_waives_screenshot_too():
    """DECISION 1 (extended 2026-12-06): a news report satisfies the
    evidence gate for the missing primary video AND the missing
    screenshot — a news-backed lead is not blocked by either."""
    missing = [f"{MISSING_EVIDENCE_PREFIX} primary_video",
               f"{MISSING_EVIDENCE_PREFIX} screenshot"]
    assert blocking_missing_evidence(missing) == []


def test_blocking_missing_evidence_no_news_keeps_screenshot_blocking():
    """Without a news report (news_report flag present), a missing
    screenshot still blocks."""
    missing = [f"{MISSING_EVIDENCE_PREFIX} primary_video",
               f"{MISSING_EVIDENCE_PREFIX} screenshot",
               f"{MISSING_EVIDENCE_PREFIX} news_report"]
    assert blocking_missing_evidence(missing) == missing


def test_blocking_missing_evidence_no_news_keeps_primary_video():
    """Without a news report (news_report flag present), the missing
    primary video still blocks."""
    missing = [f"{MISSING_EVIDENCE_PREFIX} primary_video",
               f"{MISSING_EVIDENCE_PREFIX} news_report"]
    assert blocking_missing_evidence(missing) == missing


def test_blocking_missing_evidence_empty_and_none():
    assert blocking_missing_evidence([]) == []
    assert blocking_missing_evidence(None) == []


def test_has_primary_audio():
    """DECISION 2 helper: only a podcast packet that classifies as a
    primary receipt counts — a clip, a rumor post, or a podcast
    without a URL grants no audio receipt."""
    assert has_primary_audio([podcast("p1")])
    assert has_primary_audio([podcast("p1"), rumor_post("r1")])
    assert not has_primary_audio([podcast("p1", url="")])
    assert not has_primary_audio([clip("c1")])
    assert not has_primary_audio([rumor_post("r1")])
    assert not has_primary_audio([])


def test_blocking_missing_evidence_podcast_primary_waives_all_flags():
    """DECISION 2 (2026-12-06): a podcast primary receipt counts as
    PRIMARY evidence for queue admission, same as a news report — a
    podcast-only lead carries all three flags (audio is not video,
    not a screenshot, not news), so the gate waives all three. The
    stamped flags are unchanged; only the gate's reading changes."""
    missing = [f"{MISSING_EVIDENCE_PREFIX} primary_video",
               f"{MISSING_EVIDENCE_PREFIX} screenshot",
               f"{MISSING_EVIDENCE_PREFIX} news_report"]
    assert blocking_missing_evidence(missing, [podcast("p1"),
                                               podcast("p2")]) == []


def test_blocking_missing_evidence_podcast_without_url_waives_nothing():
    """A podcast WITHOUT a URL grants no receipt, so it waives
    nothing — same rule as clips."""
    missing = [f"{MISSING_EVIDENCE_PREFIX} primary_video",
               f"{MISSING_EVIDENCE_PREFIX} screenshot",
               f"{MISSING_EVIDENCE_PREFIX} news_report"]
    assert blocking_missing_evidence(missing, [podcast("p1", url="")]) == missing


def test_blocking_missing_evidence_clip_does_not_waive_other_flags():
    """A clip satisfies primary_video by its presence (flag absent),
    but it does not waive a genuinely missing screenshot or news
    report — only news and podcast-primary receipts waive flags."""
    missing = [f"{MISSING_EVIDENCE_PREFIX} screenshot",
               f"{MISSING_EVIDENCE_PREFIX} news_report"]
    assert blocking_missing_evidence(missing, [clip("c1")]) == missing


def test_blocking_missing_evidence_podcast_needs_packets_supplied():
    """Without packets the gate cannot see the audio receipt and
    falls back to the flags-only reading — a podcast-only lead
    stays blocked until its caller passes its packets."""
    missing = [f"{MISSING_EVIDENCE_PREFIX} primary_video",
               f"{MISSING_EVIDENCE_PREFIX} screenshot",
               f"{MISSING_EVIDENCE_PREFIX} news_report"]
    assert blocking_missing_evidence(missing) == missing
    assert blocking_missing_evidence(missing, None) == missing
