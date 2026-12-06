"""Tests for task 50 — parasitic audience overlap."""

from s05_spillover.tests.helpers import load_comments
from s05_spillover.parasitic_overlap import both_directions, detect_overlap


def test_turf_war_when_fanbase_floods_with_hostility():
    data = load_comments()
    signal = detect_overlap(
        data["comments_a"], data["comments_b"], "creator_alpha", "rival_gamma"
    )
    assert signal.shared_commenters == ["fan_a1", "fan_a2", "fan_a3", "fan_a4"]
    assert signal.overlap_ratio == 0.2      # 4 of B's 20 commenters
    assert signal.hostile_ratio == 1.0      # all 4 shared authors hostile on B
    assert signal.verdict == "turf_war"


def test_reverse_direction_is_watch_not_turf_war():
    data = load_comments()
    signal = detect_overlap(
        data["comments_b"], data["comments_a"], "rival_gamma", "creator_alpha"
    )
    # Same 4 shared authors, but their A-comments carry no hostile markers.
    assert signal.overlap_ratio == 0.4
    assert signal.hostile_ratio == 0.0
    assert signal.verdict == "watch"


def test_both_directions_keys():
    data = load_comments()
    result = both_directions(
        data["comments_a"], data["comments_b"], "creator_alpha", "rival_gamma"
    )
    assert result["creator_alpha->rival_gamma"].verdict == "turf_war"
    assert result["rival_gamma->creator_alpha"].verdict == "watch"


def test_disjoint_audiences_are_none():
    a = [{"author": "fan_x1", "text": "great"}]
    b = [{"author": "fan_y1", "text": "great"}]
    signal = detect_overlap(a, b, "creator_alpha", "rival_gamma")
    assert signal.verdict == "none"
    assert signal.overlap_ratio == 0.0
    assert signal.shared_commenters == []


def test_empty_target_section_is_none_not_a_crash():
    a = [{"author": "fan_x1", "text": "great"}]
    signal = detect_overlap(a, [], "creator_alpha", "rival_gamma")
    assert signal.verdict == "none"
    assert signal.overlap_ratio == 0.0


def test_two_shared_authors_never_trigger():
    a = [{"author": f"fan_{i}", "text": "alpha"} for i in range(5)]
    b = [
        {"author": "fan_0", "text": "gamma fake fraud"},
        {"author": "fan_1", "text": "gamma fake scam"},
        {"author": "fan_z", "text": "gamma nice"},
    ]
    signal = detect_overlap(a, b, "creator_alpha", "rival_gamma")
    assert signal.verdict == "none"  # only 2 shared authors < minimum of 3
