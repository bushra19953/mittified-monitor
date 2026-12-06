"""Tests for convergence.py (task 57)."""

from conftest import make_event
from s06_comments.convergence import check_convergence

ENTS = ["alpha_creator", "beta_creator"]


def test_lock_on_two_high_signal_surfaces():
    events = [
        make_event(ENTS, platform="youtube", at="2026-12-01T10:00:00+00:00"),
        make_event(ENTS, platform="x", url="https://x.com/newsdesk/status/1",
                   at="2026-12-01T12:00:00+00:00", creator="@news_desk"),
    ]
    locks = check_convergence(events)
    assert len(locks) == 1
    lock = locks[0]
    assert lock.independent is True
    assert lock.blocked_reason == ""
    assert lock.surfaces == ["x", "youtube"]


def test_repost_of_same_origin_is_not_independent():
    events = [
        make_event(ENTS, platform="youtube", at="2026-12-01T10:00:00+00:00"),
        make_event(ENTS, platform="instagram",
                   url="https://www.instagram.com/p/FAKE1/",
                   at="2026-12-01T11:00:00+00:00", creator="@alpha_creator",
                   origin_url="https://www.youtube.com/watch?v=FAKE0001"),
    ]
    locks = check_convergence(events)
    assert len(locks) == 1
    assert locks[0].independent is False
    assert "NO_CONVERGENCE" in locks[0].blocked_reason


def test_tiktok_alone_never_counts_toward_lock():
    events = [
        make_event(ENTS, platform="youtube", at="2026-12-01T10:00:00+00:00"),
        make_event(ENTS, platform="tiktok",
                   url="https://www.tiktok.com/@fakeuser/video/1",
                   at="2026-12-01T11:00:00+00:00", creator="@clip_account"),
    ]
    locks = check_convergence(events)
    assert len(locks) == 1
    assert locks[0].independent is False
    assert locks[0].surfaces == ["youtube"]


def test_three_surfaces_lock():
    events = [
        make_event(ENTS, platform="youtube", at="2026-12-01T10:00:00+00:00"),
        make_event(ENTS, platform="x", url="https://x.com/newsdesk/status/1",
                   at="2026-12-01T11:00:00+00:00", creator="@news_desk"),
        make_event(ENTS, platform="news", url="https://example.com/news/1",
                   at="2026-12-01T12:00:00+00:00", creator="@news_desk2"),
    ]
    locks = check_convergence(events)
    assert locks[0].independent is True
    assert locks[0].surfaces == ["news", "x", "youtube"]


def test_outside_12h_window_no_lock():
    events = [
        make_event(ENTS, platform="youtube", at="2026-12-01T10:00:00+00:00"),
        make_event(ENTS, platform="x", url="https://x.com/newsdesk/status/1",
                   at="2026-12-01T23:00:00+00:00", creator="@news_desk"),
    ]
    locks = check_convergence(events)
    assert locks[0].independent is False
    assert "only 1 high-signal surface" in locks[0].blocked_reason


def test_single_surface_never_locks():
    events = [make_event(ENTS, platform="youtube",
                         at="2026-12-01T10:00:00+00:00")]
    locks = check_convergence(events)
    assert locks[0].independent is False
    assert locks[0].locked_at == ""
