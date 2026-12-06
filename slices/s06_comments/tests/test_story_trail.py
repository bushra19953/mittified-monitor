"""Tests for story_trail.py (task 56)."""

import pytest

from conftest import make_event
from s06_comments.privacy import PrivacyViolation
from s06_comments.story_trail import add_event, merge_trails, new_trail

ENTS = ["alpha_creator", "beta_creator"]


def test_merge_across_surfaces_into_one_trail():
    events = [
        make_event(ENTS, platform="youtube", at="2026-12-01T10:00:00+00:00"),
        make_event(ENTS, platform="x", url="https://x.com/fakeuser/status/1",
                   at="2026-12-01T12:00:00+00:00", creator="@news_desk"),
        make_event(ENTS, platform="instagram",
                   url="https://www.instagram.com/p/FAKE1/",
                   at="2026-12-01T14:00:00+00:00", creator="@beta_creator"),
    ]
    trails = merge_trails(events, now="2026-12-01T15:00:00+00:00")
    assert len(trails) == 1
    t = trails[0]
    assert set(t.surfaces) == {"youtube", "x", "instagram"}
    assert t.earliest_receipt_at == "2026-12-01T10:00:00+00:00"
    assert t.earliest_receipt_url == "https://www.youtube.com/watch?v=FAKE0001"
    assert t.status == "living"
    assert [e.platform for e in t.events] == ["youtube", "x", "instagram"]


def test_unrelated_entities_stay_separate():
    events = [
        make_event(["alpha_creator", "beta_creator"], at="2026-12-01T10:00:00+00:00"),
        make_event(["gamma_creator", "delta_creator"],
                   url="https://www.youtube.com/watch?v=FAKE0002",
                   at="2026-12-01T11:00:00+00:00", creator="@gamma_creator"),
    ]
    trails = merge_trails(events, now="2026-12-01T12:00:00+00:00")
    assert len(trails) == 2


def test_events_outside_time_window_split():
    events = [
        make_event(ENTS, at="2026-12-01T10:00:00+00:00"),
        make_event(ENTS, url="https://x.com/fakeuser/status/1",
                   at="2026-12-11T10:00:00+00:00", creator="@news_desk"),
    ]
    trails = merge_trails(events, now="2026-12-11T11:00:00+00:00")
    assert len(trails) == 2


def test_trail_goes_cold_after_48h_silence():
    events = [make_event(ENTS, at="2026-12-01T10:00:00+00:00")]
    trails = merge_trails(events, now="2026-12-04T10:00:00+00:00")
    assert trails[0].status == "cold"


def test_add_event_updates_surfaces_and_earliest():
    trail = new_trail(make_event(ENTS, at="2026-12-01T12:00:00+00:00"))
    earlier = make_event(ENTS, platform="x",
                         url="https://x.com/fakeuser/status/1",
                         at="2026-12-01T09:00:00+00:00", creator="@news_desk")
    add_event(trail, earlier)
    assert set(trail.surfaces) == {"youtube", "x"}
    assert trail.earliest_receipt_at == "2026-12-01T09:00:00+00:00"


def test_private_event_refused():
    bad = make_event(ENTS, platform="whatsapp")
    with pytest.raises(PrivacyViolation):
        merge_trails([bad])
