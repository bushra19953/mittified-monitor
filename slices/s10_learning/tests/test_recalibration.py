"""Tests: task 98 threshold recalibration. Fixture numbers only."""

import json
import os

import pytest

from s10_learning.performance import VideoPerformance
from s10_learning.recalibration import (
    median,
    recalibrate,
    recalibrate_and_save,
)


def _perf(ratio):
    # views_7d = ratio * baseline
    return VideoPerformance(video_id="v", lead_id="L", creator_handle="c",
                            platform="youtube", views_7d=int(ratio * 10000),
                            baseline_median_views=10000.0)


def test_median_odd_and_even():
    assert median([3.0, 1.0, 2.0]) == 2.0
    assert median([1.0, 2.0, 3.0, 4.0]) == 2.5
    with pytest.raises(ValueError):
        median([])


def test_recalibrate_moves_on_clear_shift():
    perfs = [_perf(r) for r in (2.0, 2.2, 2.4, 2.6, 3.0)]
    out = recalibrate(perfs, current=1.5)
    assert out["changed"] is True
    # median 2.4 * 0.9 = 2.16
    assert out["threshold"] == pytest.approx(2.16)


def test_recalibrate_holds_on_small_shift():
    perfs = [_perf(r) for r in (1.6, 1.7, 1.8, 1.9, 2.0)]
    out = recalibrate(perfs, current=1.6)
    # median 1.8 * 0.9 = 1.62, shift 1.25% < 10% -> hold
    assert out["changed"] is False
    assert out["threshold"] == 1.6


def test_recalibrate_holds_on_too_few_samples():
    perfs = [_perf(r) for r in (2.0, 2.5, 3.0)]
    out = recalibrate(perfs, current=1.5)
    assert out["changed"] is False


def test_recalibrate_ignores_flops_and_pending():
    perfs = [_perf(r) for r in (2.0, 2.2, 2.4, 2.6, 3.0)]
    perfs.append(VideoPerformance(video_id="f", lead_id="L", creator_handle="c",
                                  platform="youtube", views_7d=500,
                                  baseline_median_views=10000.0))  # flop
    perfs.append(VideoPerformance(video_id="p", lead_id="L", creator_handle="c",
                                  platform="youtube", views_7d=None,
                                  baseline_median_views=10000.0))  # pending
    out = recalibrate(perfs, current=1.5)
    assert out["threshold"] == pytest.approx(2.16)


def test_recalibrate_clamps_to_bounds():
    perfs = [_perf(r) for r in (50.0, 60.0, 70.0, 80.0, 90.0)]
    out = recalibrate(perfs, current=1.5)
    assert out["threshold"] == pytest.approx(10.0)


def test_recalibrate_and_save_persists(tmp_path):
    path = str(tmp_path / "thresholds.json")
    perfs = [_perf(r) for r in (2.0, 2.2, 2.4, 2.6, 3.0)]
    out = recalibrate_and_save(perfs, path=path)
    assert out["changed"] is True
    saved = json.loads((tmp_path / "thresholds.json").read_text(encoding="utf-8"))
    assert saved["velocity_threshold"] == pytest.approx(2.16)


def test_recalibrate_and_save_no_write_when_unchanged(tmp_path):
    path = str(tmp_path / "thresholds.json")
    perfs = [_perf(r) for r in (1.6, 1.7, 1.8, 1.9, 2.0)]
    out = recalibrate_and_save(perfs, path=path)
    assert out["changed"] is False
    assert not os.path.exists(path)
