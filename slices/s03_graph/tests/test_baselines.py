"""Tests for baselines.py — task 26 (median + MAD, never mean/std)."""

from s03_graph.baselines import Baseline, mad, median, rolling_baseline


def test_median_empty_is_zero():
    assert median([]) == 0.0


def test_median_odd_and_even():
    assert median([3, 1, 2]) == 2.0
    assert median([1, 2, 3, 4]) == 2.5


def test_mad_basic():
    # median 2, deviations 1, 0, 1 -> median deviation 1.
    assert mad([1, 2, 3]) == 1.0
    assert mad([]) == 0.0


def test_rolling_baseline_uses_last_20_only():
    views = [2000.0] * 25
    base = rolling_baseline(views)
    assert base.n == 20
    assert base.median_views == 2000.0


def test_one_viral_fluke_cannot_move_median_or_mad():
    # 19 ordinary videos at 2k views + one old 1M-view fluke.
    views = [2000.0] * 19 + [1_000_000.0]
    base = rolling_baseline(views)
    assert base.median_views == 2000.0
    assert base.mad_views == 0.0
    # ...and the fluke is a huge robust outlier, not a new normal.
    assert base.robust_zscore(1_000_000.0) > 100


def test_robust_zscore_zero_mad():
    base = Baseline(median_views=2000.0, mad_views=0.0, n=5)
    assert base.robust_zscore(2000.0) == 0.0
    assert base.robust_zscore(3000.0) > 0  # different value, zero spread
    assert base.robust_zscore(1000.0) < 0


def test_robust_zscore_empty_baseline():
    base = Baseline(median_views=0.0, mad_views=0.0, n=0)
    assert base.robust_zscore(9999.0) == 0.0
