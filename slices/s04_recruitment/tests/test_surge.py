"""Tests for task 38 — clash surge ranking by view-to-subscriber surge."""

from recruitment.surge import baseline_multiple, rank_clash_risers, surge_ratio


def test_surge_ratio_basic():
    assert surge_ratio(120_000, 15_000) == 8.0
    assert surge_ratio(0, 10_000) == 0.0


def test_surge_ratio_zero_subscribers_uses_views():
    assert surge_ratio(5_000, 0) == 5_000.0


def test_baseline_multiple_zero_baseline_uses_views():
    assert baseline_multiple(5_000, 0) == 5_000.0
    assert baseline_multiple(10_000, 5_000) == 2.0


def test_small_creator_outranks_stale_mega_channel():
    rows = [
        {"node_id": "mega", "views": 60_000, "subscribers": 500_000,
         "baseline_median_views": 55_000, "in_clash": True},
        {"node_id": "riser", "views": 120_000, "subscribers": 15_000,
         "baseline_median_views": 8_000, "in_clash": True},
    ]
    ranked = rank_clash_risers(rows)
    assert ranked[0]["node_id"] == "riser"
    assert ranked[0]["rank"] == 1
    assert ranked[0]["surge_ratio"] == 8.0
    assert ranked[1]["node_id"] == "mega"
    assert ranked[1]["surge_ratio"] == 0.12


def test_non_clash_rows_are_not_ranked():
    rows = [
        {"node_id": "a", "views": 9_999, "subscribers": 1,
         "baseline_median_views": 1, "in_clash": False},
        {"node_id": "b", "views": 100, "subscribers": 10_000,
         "baseline_median_views": 100, "in_clash": True},
    ]
    ranked = rank_clash_risers(rows)
    assert [r["node_id"] for r in ranked] == ["b"]


def test_tiebreak_is_baseline_multiple_then_views():
    rows = [
        {"node_id": "x", "views": 20_000, "subscribers": 10_000,
         "baseline_median_views": 20_000, "in_clash": True},
        {"node_id": "y", "views": 20_000, "subscribers": 10_000,
         "baseline_median_views": 5_000, "in_clash": True},
    ]
    ranked = rank_clash_risers(rows)
    assert ranked[0]["node_id"] == "y"  # same surge, higher baseline multiple


def test_input_rows_are_not_mutated():
    rows = [{"node_id": "a", "views": 100, "subscribers": 10,
             "baseline_median_views": 10, "in_clash": True}]
    rank_clash_risers(rows)
    assert "rank" not in rows[0]
    assert "surge_ratio" not in rows[0]


def test_empty_input_ranks_nothing():
    assert rank_clash_risers([]) == []
