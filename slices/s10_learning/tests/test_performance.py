"""Tests: task 94 performance feedback. Fixture numbers only, no network."""

import pytest

from mittified_monitor.core.store import JsonlStore
from s10_learning.learning import Weights
from s10_learning.performance import (
    VideoPerformance,
    apply_performance,
    velocity_ratio,
    verdict,
)


def _perf(views_48h=None, views_7d=None, baseline=10000.0):
    return VideoPerformance(video_id="v1", lead_id="L1",
                            creator_handle="fixture-alpha", platform="youtube",
                            views_48h=views_48h, views_7d=views_7d,
                            baseline_median_views=baseline)


def test_hit_above_baseline():
    assert verdict(_perf(views_7d=15000)) == "hit"


def test_flop_below_baseline():
    assert verdict(_perf(views_7d=4000)) == "flop"


def test_pending_without_7d():
    assert verdict(_perf(views_48h=9000)) == "pending"


def test_early_flop_warning():
    assert verdict(_perf(views_48h=3000)) == "early-flop-warning"


def test_velocity_ratio():
    assert velocity_ratio(_perf(views_7d=20000)) == pytest.approx(2.0)
    assert velocity_ratio(_perf()) is None


def test_flop_drops_platform_and_creator_weights(tmp_path):
    w = Weights(path=str(tmp_path / "w.json"))
    out = apply_performance(w, _perf(views_7d=2000))
    assert out["verdict"] == "flop"
    assert w.get("platform:youtube") == pytest.approx(0.85)
    assert w.get("creator:fixture-alpha") == pytest.approx(0.85)


def test_hit_lifts_weights_slightly(tmp_path):
    w = Weights(path=str(tmp_path / "w.json"))
    apply_performance(w, _perf(views_7d=30000))
    assert w.get("platform:youtube") == pytest.approx(1.05)


def test_pending_changes_nothing(tmp_path):
    w = Weights(path=str(tmp_path / "w.json"))
    out = apply_performance(w, _perf(views_48h=9000))
    assert out["verdict"] == "pending" and out["changes"] == {}
    assert w.get("platform:youtube") == pytest.approx(1.0)


def test_outcome_ledgered(tmp_path):
    store = JsonlStore("performance_feedback", base=str(tmp_path))
    apply_performance(Weights(path=str(tmp_path / "w.json")),
                      _perf(views_7d=1000), store=store)
    rows = store.read_all()
    assert len(rows) == 1 and rows[0]["verdict"] == "flop"
    assert rows[0]["video_id"] == "v1"
