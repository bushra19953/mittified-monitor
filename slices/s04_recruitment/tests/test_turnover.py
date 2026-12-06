"""Tests for task 31 — discovery health by entity turnover."""

import os
import sys

# publish_widened_terms uses the s02 config file API at runtime;
# the slices dir must be importable (same as the s03 conftest).
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest
from fixtures import daily_sets

from recruitment.turnover import (
    assess_discovery_health,
    dominant_handles,
    jaccard_turnover,
    turnover_over_window,
    widen_search_terms,
)


def test_jaccard_turnover_identical_is_zero():
    assert jaccard_turnover({"a", "b"}, {"a", "b"}) == 0.0


def test_jaccard_turnover_disjoint_is_one():
    assert jaccard_turnover({"a"}, {"b"}) == 1.0


def test_jaccard_turnover_partial():
    assert jaccard_turnover({"a", "b"}, {"b", "c"}) == pytest.approx(2 / 3)


def test_jaccard_turnover_empty_sets_is_zero():
    assert jaccard_turnover(set(), set()) == 0.0


def test_turnover_over_window_needs_two_days():
    assert turnover_over_window([{"a"}]) == 0.0
    assert turnover_over_window([]) == 0.0


def test_dominance_detected_at_ten_shared_handles():
    sets = daily_sets(days=7, shared=10, fresh_per_day=5)
    dominated, shared = dominant_handles(sets)
    assert dominated is True
    assert len(shared) == 10


def test_dominance_not_triggered_below_ten_shared():
    sets = daily_sets(days=7, shared=9, fresh_per_day=5)
    dominated, shared = dominant_handles(sets)
    assert dominated is False
    assert len(shared) == 9


def test_dominance_needs_full_seven_day_window():
    sets = daily_sets(days=6, shared=15, fresh_per_day=0)
    dominated, _ = dominant_handles(sets)
    assert dominated is False


def test_dominance_uses_top_twenty_of_ordered_days():
    # 25 handles every day, but the top-20 rotates: no 10-handle core survives.
    days = [[f"fixture_rot_{d}_{i:02d}" for i in range(20)] for d in range(7)]
    dominated, shared = dominant_handles(days)
    assert dominated is False
    assert shared == []


def test_widen_search_terms_adds_adjacent_niches():
    widened = widen_search_terms(["drama"], niches=["esports", "rap"])
    assert "pmgc" in widened
    assert "diss track" in widened
    assert widened[0] == "drama"


def test_widen_search_terms_dedupes_case_insensitively():
    widened = widen_search_terms(["PMGC"], niches=["esports"])
    assert widened.count("pmgc") == 0  # already present as PMGC
    assert "pubg mobile esports" in widened


def test_assess_health_dominated_widens_terms():
    health = assess_discovery_health(
        daily_sets(days=7, shared=12), ["drama"], niches=["civic"]
    )
    assert health.dominated is True
    assert len(health.dominant_handles) == 12
    assert "fir" in health.widened_terms
    assert "widened" in health.recommendation


def test_assess_health_healthy_when_turnover_high():
    day_a = {f"fixture_a_{i}" for i in range(20)}
    day_b = {f"fixture_b_{i}" for i in range(20)}
    health = assess_discovery_health([day_a, day_b], ["drama"])
    assert health.dominated is False
    assert health.turnover == 1.0
    assert health.widened_terms == []
    assert "healthy" in health.recommendation


def test_assess_health_low_turnover_warns_without_dominance():
    same = {f"fixture_same_{i}" for i in range(5)}
    health = assess_discovery_health([same, same, same], ["drama"])
    assert health.dominated is False  # window shorter than 7 days
    assert health.turnover == 0.0
    assert "below the healthy floor" in health.recommendation


def test_assess_health_accepts_ordered_list_daily_windows():
    # Regression: ordered-list days (the shape dominant_handles documents)
    # used to crash assess_discovery_health with
    # TypeError: unsupported operand type(s) for |: 'list' and 'list',
    # because turnover_over_window passed raw lists to jaccard_turnover.
    days = [[f"fixture_list_{i:02d}" for i in range(20)] for _ in range(7)]
    health = assess_discovery_health(days, ["drama"], niches=["civic"])
    assert health.dominated is True
    assert len(health.dominant_handles) == 20
    assert health.turnover == 0.0
    assert "fir" in health.widened_terms


def test_jaccard_turnover_accepts_lists():
    assert jaccard_turnover(["a", "b"], ["b", "c"]) == pytest.approx(2 / 3)
    assert turnover_over_window([["a", "b"], ["b", "c"]]) == pytest.approx(2 / 3)


# --- task 31: widened terms reach the sweep's search terms --------------------

def test_publish_widened_terms_writes_search_section(tmp_path):
    from s02_sweep.config import load_config
    from recruitment.turnover import publish_widened_terms

    cfg_path = str(tmp_path / "config.ini")
    merged = publish_widened_terms(cfg_path, ["diss track", "fir"])
    assert merged == ["diss track", "fir"]
    cfg = load_config(cfg_path)
    assert cfg.get("search", "terms") == "diss track, fir"
    # A second publish keeps operator terms first and dedupes.
    merged = publish_widened_terms(cfg_path, ["FIR", "rap battle"])
    assert merged == ["diss track", "fir", "rap battle"]
    assert load_config(cfg_path).get("search", "terms") == (
        "diss track, fir, rap battle")


def test_publish_keeps_existing_operator_terms(tmp_path):
    from s02_sweep.config import load_config, save_config
    from recruitment.turnover import publish_widened_terms

    cfg_path = str(tmp_path / "config.ini")
    cfg = load_config(cfg_path)
    cfg.add_section("search")
    cfg.set("search", "terms", "drama, feud")
    save_config(cfg, cfg_path)
    merged = publish_widened_terms(cfg_path, ["diss track"])
    assert merged == ["drama", "feud", "diss track"]
