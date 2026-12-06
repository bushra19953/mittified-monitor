"""Tests for the s10 early-trend wiring: flash alerts (task 82),
story-surface badges (task 91), and distribution-derived threshold
recalibration (task 98 fallback). Fixtures only, no network.
"""

from mittified_monitor.core.models import Lead
from s10_learning.badges import badge_for_surfaces, flash_alert, priority_badge
from s10_learning.recalibration import recalibrate_from_distribution


def _lead(platforms):
    return Lead(lead_id="lead-x", title="x", platforms=list(platforms))


# --- badges ---------------------------------------------------------------------

def test_badge_two_core_surfaces():
    assert priority_badge(_lead(["youtube", "news"])) == "PRIORITY"
    assert badge_for_surfaces(["youtube", "news"]) == "PRIORITY"


def test_badge_three_or_more_surfaces_is_multi():
    assert priority_badge(_lead(["youtube", "news", "x"])) == "PRIORITY · MULTI-SURFACE"
    assert badge_for_surfaces({"youtube", "news", "instagram"}) == "PRIORITY · MULTI-SURFACE"


def test_badge_podcasts_is_not_a_core_surface():
    # Podcasts are a live surface but not in the SOP core-surface list
    # for the priority badge — youtube+podcasts earns no badge.
    assert badge_for_surfaces(["youtube", "podcasts"]) == ""
    assert badge_for_surfaces(["news", "podcasts"]) == ""


def test_badge_single_surface_is_empty():
    assert badge_for_surfaces(["youtube"]) == ""
    assert badge_for_surfaces([]) == ""


# --- flash alerts (task 82) ------------------------------------------------------

def test_flash_triggers_at_three_x_across_two_surfaces():
    # Baseline 0.5 mentions/hour -> 1.0 expected in 2h; 3 mentions = 3x.
    result = flash_alert(recent_2h_mentions=3, baseline_per_hour=0.5,
                         surface_count=2)
    assert result["triggered"] is True
    assert result["ratio"] == 3.0


def test_flash_does_not_trigger_below_three_x():
    result = flash_alert(recent_2h_mentions=2, baseline_per_hour=0.5,
                         surface_count=2)
    assert result["triggered"] is False
    assert result["ratio"] == 2.0


def test_flash_needs_two_surfaces():
    result = flash_alert(recent_2h_mentions=30, baseline_per_hour=0.5,
                         surface_count=1)
    assert result["triggered"] is False


def test_flash_never_triggers_without_a_baseline():
    # First sighting: baseline 0. No measured ratio exists, however many
    # mentions arrived in the last 2h — never call it a 3x spike.
    result = flash_alert(recent_2h_mentions=50, baseline_per_hour=0.0,
                         surface_count=3)
    assert result["triggered"] is False
    assert result["ratio"] is None


def test_flash_never_triggers_on_a_thin_baseline():
    # Baseline 1 mention/active-day -> 0.083 expected in 2h. One single
    # mention would read as a 12x "flash" — that is one packet, not a
    # breakout, so the thin baseline refuses instead of firing.
    result = flash_alert(recent_2h_mentions=1, baseline_per_hour=1.0 / 24,
                         surface_count=2)
    assert result["triggered"] is False
    assert result["ratio"] is None
    assert "too thin" in result["reason"]


# --- distribution recalibration (task 98 fallback) ---------------------------------

def test_distribution_recalibration_flat_distribution_pulls_threshold_down():
    # Ratios clustered at 1.0 with one 4.0 outlier: median 1.0, MAD 0.0
    # (the outlier cannot move a median) -> candidate 1.0, a 33% move
    # down from 1.5, so the threshold moves DOWN. A flat world needs a
    # lower spike bar, not the same one.
    result = recalibrate_from_distribution(
        [1.0, 1.0, 1.0, 1.0, 1.0, 4.0], current=1.5)
    assert result["changed"] is True
    assert result["threshold"] == 1.0
    assert result["source"] == "distribution"


def test_distribution_recalibration_uses_median_plus_three_mad():
    # Ratios 0.8..2.0: median 1.4, MAD 0.4 -> candidate 2.6, a >= 10%
    # move from 1.5, so the threshold moves.
    ratios = [0.8, 1.0, 1.2, 1.4, 1.6, 1.8, 2.0]
    result = recalibrate_from_distribution(ratios, current=1.5)
    assert result["changed"] is True
    assert result["threshold"] == 2.6
    assert result["source"] == "distribution"


def test_distribution_recalibration_needs_samples():
    result = recalibrate_from_distribution([2.5, 3.0], current=1.5)
    assert result["changed"] is False
    assert "only 2 measured ratios" in result["reason"]


def test_distribution_recalibration_ignores_no_baseline_ratios():
    # None / <= 0 entries are not ratios and must not count as samples.
    # Clean ratios [1.0, 1.2, 1.4, 1.6, 1.8]: median 1.4, MAD 0.2 ->
    # candidate 2.0, a >= 10% move from 1.5.
    result = recalibrate_from_distribution(
        [None, 0.0, 1.0, 1.2, 1.4, 1.6, 1.8], current=1.5)
    assert result["changed"] is True
    assert result["threshold"] == 2.0
