"""Tests for proof_requests.py (task 51)."""

from conftest import make_comment, make_thread
from s06_comments.proof_requests import (
    group_proof_requests,
    is_proof_request,
    normalize_question,
)


def test_roman_urdu_variants_fold_to_one_signature():
    assert normalize_question("suboot dikhao") == normalize_question("saboot dikhao")
    assert normalize_question("suboot dikhao") == "proof show"


def test_proof_request_detection():
    assert is_proof_request(make_comment("suboot dikhao bhai")) is True
    assert is_proof_request(make_comment("full clip kahan hai?")) is True
    assert is_proof_request(make_comment("nice video")) is False
    assert is_proof_request(make_comment("2:34 pe kya tha?")) is True


def test_group_across_adjacent_sections():
    t1 = make_thread([make_comment("suboot dikhao", comment_id="a1",
                                   created_at="2026-12-01T10:00:00+00:00")],
                     thread_id="t1", platform="youtube")
    t2 = make_thread([make_comment("saboot dikhao", comment_id="a2",
                                   created_at="2026-12-01T11:00:00+00:00")],
                     thread_id="t2", platform="x",
                     post_url="https://x.com/fakeuser/status/123",
                     post_id="123")
    groups = group_proof_requests([t1, t2])
    assert len(groups) == 1
    g = groups[0]
    assert g.count == 2
    assert g.unanswered is True
    assert set(g.platforms) == {"youtube", "x"}
    # 2 occurrences x 1.25 cross-surface bonus x 1.0 unanswered
    assert g.brewing_score == 2.5


def test_creator_reply_marks_group_answered():
    t1 = make_thread([
        make_comment("suboot dikhao", comment_id="a1",
                     created_at="2026-12-01T10:00:00+00:00"),
        make_comment("yahan hai clip", comment_id="a2", is_creator_reply=True,
                     created_at="2026-12-01T10:30:00+00:00"),
    ], thread_id="t1")
    t2 = make_thread([make_comment("suboot dikhao", comment_id="b1",
                                   created_at="2026-12-01T11:00:00+00:00")],
                     thread_id="t2", platform="x",
                     post_url="https://x.com/fakeuser/status/123", post_id="123")
    groups = group_proof_requests([t1, t2])
    assert len(groups) == 1
    assert groups[0].unanswered is False
    assert groups[0].brewing_score == 0.62  # 2 * 1.25 * 0.25


def test_single_occurrence_is_not_a_group():
    t1 = make_thread([make_comment("suboot dikhao", comment_id="a1")])
    assert group_proof_requests([t1]) == []


def test_different_questions_stay_separate():
    t1 = make_thread([
        make_comment("suboot dikhao", comment_id="a1"),
        make_comment("suboot dikhao", comment_id="a2"),
        make_comment("full clip kahan hai?", comment_id="a3"),
        make_comment("full clip kahan hai?", comment_id="a4"),
    ])
    groups = group_proof_requests([t1])
    assert len(groups) == 2
    assert {g.signature for g in groups} == {"proof show", "clip full where"}


def test_bare_proof_does_not_merge_across_posts():
    t1 = make_thread([make_comment("proof?", comment_id="a1"),
                      make_comment("proof?", comment_id="a2")],
                     thread_id="t1", post_id="FAKE0001")
    # NOTE: the comments themselves must carry t2's post id — the group
    # signature is anchored to comment.post_id, not the thread's.
    t2 = make_thread([make_comment("proof?", comment_id="b1", post_id="FAKE0002",
                                   post_url="https://www.youtube.com/watch?v=FAKE0002"),
                      make_comment("proof?", comment_id="b2", post_id="FAKE0002",
                                   post_url="https://www.youtube.com/watch?v=FAKE0002")],
                     thread_id="t2", post_id="FAKE0002",
                     post_url="https://www.youtube.com/watch?v=FAKE0002")
    groups = group_proof_requests([t1, t2])
    assert len(groups) == 2  # anchored per post, not one mega-group
    assert all(g.count == 2 for g in groups)
