"""Tests: task 94 performance feedback. Fixture numbers only, no network."""

import os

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


# --- Task 94 stage: fetch 48h/7d counts, apply via apply_performance ---

from s10_learning.performance import run_performance_stage


def _cover(base, video_id="v1", covered_at="2026-11-20T00:00:00+00:00",
           baseline=10000.0, creator="fixture-alpha", platform="youtube"):
    JsonlStore("covered_videos", base=base).append({
        "video_id": video_id, "lead_id": "L1", "creator_handle": creator,
        "platform": platform,
        "source_url": f"https://www.youtube.com/watch?v={video_id}",
        "covered_at": covered_at, "baseline_median_views": baseline,
    })


def _fake_fetch(views):
    def _fetch(url):
        return {"view_count": views, "title": "fixture video",
                "tls_verified": True}
    return _fetch


def test_run_performance_stage_flop_drops_weights(tmp_path):
    base = str(tmp_path)
    _cover(base)  # covered 2026-11-20; now 2026-12-06 -> 7d observation
    result = run_performance_stage(
        base, fetch_fn=_fake_fetch(2000), now="2026-12-06T09:00:00+00:00")
    assert result["fetched"] == 1 and result["applied"] == 1
    assert result["flops"] == 1 and result["hits"] == 0
    w = Weights(path=os.path.join(base, "weights.json"))
    assert w.get("platform:youtube") == pytest.approx(0.85)
    assert w.get("creator:fixture-alpha") == pytest.approx(0.85)
    rows = JsonlStore("performance", base=base).read_all()
    assert len(rows) == 1
    assert rows[0]["verdict"] == "flop" and rows[0]["views_7d"] == 2000
    assert rows[0]["applied"] is True
    # Re-run: the 7d outcome is already applied — never double-counted.
    again = run_performance_stage(
        base, fetch_fn=_fake_fetch(2000), now="2026-12-06T09:00:00+00:00")
    assert again["applied"] == 0 and again["fetched"] == 0
    assert Weights(path=os.path.join(base, "weights.json")).get(
        "platform:youtube") == pytest.approx(0.85)


def test_run_performance_stage_48h_observation_is_pending(tmp_path):
    base = str(tmp_path)
    _cover(base, covered_at="2026-12-04T09:00:00+00:00")  # 48h old, < 7d
    result = run_performance_stage(
        base, fetch_fn=_fake_fetch(9000), now="2026-12-06T09:00:00+00:00")
    assert result["fetched"] == 1 and result["applied"] == 0
    assert result["pending"] == 1
    rows = JsonlStore("performance", base=base).read_all()
    assert rows[0]["views_48h"] == 9000 and rows[0].get("views_7d") is None
    assert rows[0]["verdict"] == "pending"


def test_run_performance_stage_skips_too_early_no_baseline_and_failed(tmp_path):
    base = str(tmp_path)
    _cover(base, video_id="young", covered_at="2026-12-06T08:00:00+00:00")
    _cover(base, video_id="nobase", covered_at="2026-11-20T00:00:00+00:00",
           baseline=0.0)

    def _boom(url):
        raise RuntimeError("yt-dlp failed for test")

    _cover(base, video_id="unfetchable",
           covered_at="2026-11-20T00:00:00+00:00")
    result = run_performance_stage(
        base, fetch_fn=_boom, now="2026-12-06T09:00:00+00:00")
    assert result["skipped_too_early"] == 1
    assert result["skipped_no_baseline"] == 1
    assert result["fetched"] == 0 and result["applied"] == 0
    assert len(result["fetch_failed"]) == 1
    assert "unfetchable" in result["fetch_failed"][0]
    # Nothing was ever scored as a flop for lack of data.
    assert not os.path.exists(os.path.join(base, "weights.json"))


def test_run_performance_stage_recalibrates_threshold(tmp_path):
    """Task 98: after performance is recorded, the velocity threshold
    moves — 5 winning videos at 2.4x median pull it 1.5 -> 2.16."""
    base = str(tmp_path)
    store = JsonlStore("performance", base=base)
    for i in range(5):
        store.append({
            "video_id": f"hit{i}", "lead_id": f"L{i}",
            "creator_handle": "fixture-alpha", "platform": "youtube",
            "views_7d": 24000, "baseline_median_views": 10000.0,
            "verdict": "hit", "applied": True,
            "recorded_at": "2026-12-05T00:00:00+00:00",
        })
    _cover(base, video_id="flop1", covered_at="2026-11-20T00:00:00+00:00")
    result = run_performance_stage(
        base, fetch_fn=_fake_fetch(2000), now="2026-12-06T09:00:00+00:00")
    assert result["flops"] == 1
    recal = result["recalibration"]
    assert recal["changed"] is True
    assert recal["threshold"] == pytest.approx(2.16)
    import json as _json

    thresholds = _json.loads(
        open(os.path.join(base, "thresholds.json"), encoding="utf-8").read())
    assert thresholds["velocity_threshold"] == pytest.approx(2.16)
