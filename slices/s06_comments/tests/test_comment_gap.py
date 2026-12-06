"""Tests for first-50 comment-gap mining (human route, SOP tasks 65/78/96).

Fixtures only: fictional threads/handles, no network, no real data.
"""

from __future__ import annotations

import pytest

from conftest import make_comment, make_thread
from s06_comments.comment_gap import (
    GAP_CHECKLIST,
    MAX_BATCH_ITEMS,
    MAX_COMMENTS_PER_ITEM,
    build_gap_items,
    chunk_gap_items,
    comment_gap_item,
    gap_batch_markdown,
    record_human_gap_reading,
)
from s06_comments.privacy import PrivacyViolation


def _thread(video_id, n_comments, *, creator="@alpha_creator"):
    comments = [
        make_comment(f"comment number {i} proof? suboot dikhao",
                     comment_id=f"c{i}", post_id=video_id)
        for i in range(n_comments)
    ]
    return make_thread(comments, post_id=video_id,
                       post_url=f"https://www.youtube.com/watch?v={video_id}",
                       creator=creator)


# ---------------------------------------------------------------------------
# Item building
# ---------------------------------------------------------------------------

def test_gap_item_caps_at_first_50():
    thread = _thread("FAKE0001AAA", 73)
    item = comment_gap_item(thread, khabri_covered=True)
    assert item["kind"] == "comment_gap"
    assert len(item["comments"]) == MAX_COMMENTS_PER_ITEM == 50
    assert item["comment_count"] == 73
    assert item["khabri_covered"] is True
    assert "proof" in item["text"].lower()
    assert "biased" in item["text"].lower()
    assert item["source_url"].endswith("FAKE0001AAA")


def test_gap_item_checklist_covers_task_65_questions():
    text = "\n".join(GAP_CHECKLIST).lower()
    assert "proof" in text and "full clip" in text
    assert "biased" in text
    assert "primary receipt" in text
    assert "earlier origin" in text


def test_gap_item_refuses_open_discovery():
    thread = _thread("FAKE0001AAA", 5)
    with pytest.raises(ValueError, match="neither khabri_covered nor"):
        comment_gap_item(thread, khabri_covered=False)


def test_gap_item_refuses_empty_thread_without_url():
    from s06_comments.comment_models import CommentThread
    empty = CommentThread(thread_id="t0", platform="youtube",
                          post_url="", post_id="", creator_handle="")
    with pytest.raises(ValueError, match="no comments and no source URL"):
        comment_gap_item(empty, khabri_covered=True)


def test_gap_item_allows_empty_thread_with_url_for_human_read():
    from s06_comments.comment_models import CommentThread
    empty = CommentThread(
        thread_id="t0", platform="youtube",
        post_url="https://www.youtube.com/watch?v=FAKE0001AAA",
        post_id="FAKE0001AAA", creator_handle="")
    item = comment_gap_item(empty, khabri_covered=True)
    assert item["comments"] == []
    assert item["comment_count"] == 0
    assert "open the URL in your own browser" in item["text"]


def test_dormant_khabri_yt_flagged():
    thread = _thread("FAKE0002BBB", 3)
    item = comment_gap_item(thread, khabri_covered=False,
                            dormant_khabri_yt=True)
    assert item["dormant_khabri_yt"] is True
    assert "task 96" in item["text"]


# ---------------------------------------------------------------------------
# build_gap_items: eligibility + named skips
# ---------------------------------------------------------------------------

def test_build_gap_items_splits_eligible_and_skipped():
    covered = _thread("FAKE0001AAA", 10)
    uncovered = _thread("FAKE0003CCC", 10)
    dormant = _thread("FAKE0002BBB", 4)
    items, skipped = build_gap_items(
        [covered, uncovered, dormant],
        khabri_covered_ids={"FAKE0001AAA"},
        dormant_khabri_yt_ids={"FAKE0002BBB"})
    assert [i["video_id"] for i in items] == ["FAKE0001AAA", "FAKE0002BBB"]
    assert len(skipped) == 1
    assert skipped[0]["video_id"] == "FAKE0003CCC"
    assert "NOT_GAP_TERRITORY" in skipped[0]["reason"]


def test_build_gap_items_empty_input():
    assert build_gap_items([], khabri_covered_ids=set()) == ([], [])


# ---------------------------------------------------------------------------
# Batching (<= 5) and markdown
# ---------------------------------------------------------------------------

def test_chunk_gap_items_max_five():
    items = [{"item_id": f"gap-{i}"} for i in range(12)]
    chunks = chunk_gap_items(items)
    assert [len(c) for c in chunks] == [5, 5, 2]
    with pytest.raises(ValueError, match="<= 5"):
        chunk_gap_items(items, size=6)


def test_gap_batch_markdown_is_paste_ready():
    thread = _thread("FAKE0001AAA", 3)
    item = comment_gap_item(thread, khabri_covered=True)
    md = gap_batch_markdown("gemini-comment_gap-001", [item])
    assert md.startswith("# Gemini Web batch gemini-comment_gap-001")
    assert "https://www.youtube.com/watch?v=FAKE0001AAA" in md
    assert "comment number 0 proof?" in md
    assert "WHAT TO CHECK IN THE FIRST 50 COMMENTS" in md


# ---------------------------------------------------------------------------
# Recording the human's answer
# ---------------------------------------------------------------------------

def test_record_finding_is_rumor_never_receipt():
    result = record_human_gap_reading(
        item_id="gap-FAKE0001AAA", video_id="FAKE0001AAA",
        post_url="https://www.youtube.com/watch?v=FAKE0001AAA",
        summary="12 comments ask for proof, none answered; no receipt.",
        gaps=["proof", "missing_receipt"],
        submitted_by="zubair",
        quoted_comments=["suboot dikhao bhai", "full clip kahan hai?"])
    finding = result["finding"]
    assert finding["verdict"] == "gap_found"
    assert finding["evidence"] == "rumor"
    assert finding["origin"] == "gemini_web_human_reading"
    assert finding["gaps"] == ["proof", "missing_receipt"]
    thread = result["thread"]
    assert thread is not None
    # Human-quoted comments are manual-only inputs, never "public".
    assert all(c.source == "manual_tip" for c in thread.comments)
    assert [c.text for c in thread.comments] == [
        "suboot dikhao bhai", "full clip kahan hai?"]


def test_record_no_gap_verdict():
    result = record_human_gap_reading(
        item_id="gap-FAKE0001AAA", video_id="FAKE0001AAA",
        post_url="https://www.youtube.com/watch?v=FAKE0001AAA",
        summary="Comments are all praise; nothing unanswered.",
        gaps=["no_gap"], submitted_by="zubair")
    assert result["finding"]["verdict"] == "no_gap"
    assert result["thread"] is None


def test_record_rejects_unknown_gap_kind():
    with pytest.raises(ValueError, match="unknown gap kind"):
        record_human_gap_reading(
            item_id="gap-FAKE0001AAA", video_id="FAKE0001AAA",
            post_url="https://www.youtube.com/watch?v=FAKE0001AAA",
            summary="x", gaps=["alien_conspiracy"], submitted_by="zubair")


def test_record_rejects_empty_summary():
    with pytest.raises(ValueError, match="non-empty summary"):
        record_human_gap_reading(
            item_id="gap-FAKE0001AAA", video_id="FAKE0001AAA",
            post_url="https://www.youtube.com/watch?v=FAKE0001AAA",
            summary="   ", gaps=["no_gap"], submitted_by="zubair")


def test_record_requires_provenance():
    with pytest.raises(PrivacyViolation, match="MISSING_TIP_PROVENANCE"):
        record_human_gap_reading(
            item_id="gap-FAKE0001AAA", video_id="FAKE0001AAA",
            post_url="https://www.youtube.com/watch?v=FAKE0001AAA",
            summary="x", gaps=["no_gap"], submitted_by="")
