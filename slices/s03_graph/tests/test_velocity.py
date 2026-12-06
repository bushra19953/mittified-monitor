"""Tests for velocity.py — tasks 25, 27, 28."""

from s03_graph.velocity import (
    authenticity,
    baseline_rate_per_min,
    breakout_score,
    comment_to_view_ratio,
    first_hour_acceleration,
    views_per_hour,
)


def test_views_per_hour():
    assert views_per_hour(120_000, 600) == 12_000.0
    assert views_per_hour(1_000, 0) == 0.0
    assert views_per_hour(1_000, -5) == 0.0


def test_breakout_small_creator_outranks_stale_mega_channel():
    # SOP task 25 example shape: 15k-sub creator hitting 120k views.
    small = breakout_score(120_000, 600, 2_000)   # 12,000 vph / 2,000 median
    mega = breakout_score(500_000, 600, 200_000)  # 50,000 vph / 200,000 median
    assert small == 6.0
    assert mega == 0.25
    assert small > mega


def test_breakout_no_baseline_is_zero():
    assert breakout_score(100_000, 60, 0) == 0.0


def test_baseline_rate_per_min_uses_median():
    history = [
        {"views": 3000, "age_min": 30},   # 100/min
        {"views": 3000, "age_min": 30},   # 100/min
        {"views": 3000, "age_min": 30},   # 100/min
        {"views": 60000, "age_min": 30},  # 2000/min fluke — must not move it
    ]
    assert baseline_rate_per_min(history) == 100.0
    assert baseline_rate_per_min([]) == 0.0


def test_first_hour_acceleration_window():
    # 3,000 views at 30 min against a 50/min baseline rate -> 2.0x pace.
    assert first_hour_acceleration(3000, 30, 50.0) == 2.0
    assert first_hour_acceleration(3000, 15, 50.0) == 4.0
    assert first_hour_acceleration(3000, 60, 50.0) == 1.0
    # Outside minutes 15-60 the metric is undefined, not zero.
    assert first_hour_acceleration(3000, 10, 50.0) is None
    assert first_hour_acceleration(3000, 90, 50.0) is None
    assert first_hour_acceleration(3000, 30, 0.0) is None


def test_comment_to_view_ratio():
    assert comment_to_view_ratio(2400, 120_000) == 0.02
    assert comment_to_view_ratio(5, 0) == 0.0


def test_authenticity_genuine_eruption():
    res = authenticity(views=120_000, comments=2400,
                       shares_first_hour=900, share_baseline_per_hour=500)
    assert res["verdict"] == "genuine"
    assert "genuine_eruption" in res["flags"]
    assert res["score"] > 0.5


def test_authenticity_suspicious_boost():
    # Huge views, almost no comments: bought / bot traffic shape.
    res = authenticity(views=100_000, comments=40,
                       shares_first_hour=10, share_baseline_per_hour=500)
    assert res["verdict"] == "suspicious"
    assert "low_comment_ratio" in res["flags"]


def test_authenticity_uncertain_middle():
    res = authenticity(views=10_000, comments=15,
                       shares_first_hour=100, share_baseline_per_hour=500)
    assert res["verdict"] == "uncertain"
