"""Tests: task 91 priority badges. Fixture handles only, no network."""

from mittified_monitor.core.models import Lead
from s10_learning.badges import (
    BADGE_MULTI,
    BADGE_TWO,
    annotate,
    badge_level,
    core_surfaces,
    priority_badge,
)


def _lead(platforms):
    return Lead(lead_id="L1", title="t", platforms=platforms,
                earliest_receipt_url="https://example.invalid/r")


def test_single_surface_no_badge():
    assert priority_badge(_lead(["youtube"])) == ""
    assert badge_level(_lead(["youtube"])) == 0


def test_two_surfaces_priority():
    lead = _lead(["youtube", "instagram"])
    assert priority_badge(lead) == BADGE_TWO
    assert badge_level(lead) == 1


def test_three_plus_surfaces_multi():
    lead = _lead(["youtube", "x", "tiktok", "news"])
    assert priority_badge(lead) == BADGE_MULTI
    assert badge_level(lead) == 2


def test_non_core_platform_ignored():
    assert priority_badge(_lead(["youtube", "podcast"])) == ""


def test_case_and_duplicate_insensitive():
    lead = _lead(["YouTube", "YOUTUBE", "X"])
    assert core_surfaces(lead) == {"youtube", "x"}
    assert badge_level(lead) == 1


def test_annotate_carries_badge():
    d = annotate(_lead(["youtube", "facebook"]))
    assert d["badge"] == BADGE_TWO
    assert d["core_surfaces"] == ["facebook", "youtube"]
