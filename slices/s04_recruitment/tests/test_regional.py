"""Tests for task 40 — regional/niche surfacing on breakout velocity."""

from recruitment.models import RecruitmentCandidate
from recruitment.regional import breakout_velocity, surface_regional_risers


def _cand(handle, niche, region, velocity):
    return RecruitmentCandidate(
        candidate_id=f"cand-{handle}", handle=handle,
        source="regional", niche=niche, region=region, velocity=velocity,
    )


def test_breakout_velocity_formula():
    # 12,000 views in 60 min at a 100 views/min baseline rate -> 2.0
    assert breakout_velocity(12_000, 60, 100) == 2.0
    assert breakout_velocity(0, 60, 100) == 0.0


def test_breakout_velocity_zero_inputs_are_zero():
    assert breakout_velocity(1_000, 0, 100) == 0.0
    assert breakout_velocity(1_000, 60, 0) == 0.0


def test_gaming_riser_above_threshold_surfaces():
    cands = [_cand("g1", "gaming", "PK", 3.5), _cand("g2", "gaming", "PK", 2.9)]
    out = surface_regional_risers(cands)
    assert [c.handle for c in out] == ["g1"]


def test_thresholds_differ_by_niche():
    cands = [
        _cand("m1", "music", "IN", 2.6),   # music threshold 2.5 -> surfaces
        _cand("g1", "gaming", "IN", 2.6),  # gaming threshold 3.0 -> does not
        _cand("l1", "lifestyle", "PK", 2.0),  # lifestyle threshold 2.0 -> surfaces
    ]
    out = surface_regional_risers(cands)
    assert [c.handle for c in out] == ["m1", "l1"]


def test_unknown_niche_and_region_filtered_out():
    cands = [
        _cand("x1", "cooking", "PK", 99.0),
        _cand("x2", "gaming", "UK", 99.0),
        _cand("x3", "gaming", "", 99.0),
    ]
    assert surface_regional_risers(cands) == []


def test_surfaced_ranked_by_velocity_descending():
    cands = [
        _cand("p1", "podcasts", "PK/IN", 2.6),
        _cand("p2", "podcasts", "PK", 9.0),
        _cand("p3", "podcasts", "IN", 4.0),
    ]
    out = surface_regional_risers(cands)
    assert [c.handle for c in out] == ["p2", "p3", "p1"]


def test_threshold_override_table_is_honoured():
    cands = [_cand("g1", "gaming", "PK", 2.5)]
    assert surface_regional_risers(cands) == []
    assert len(surface_regional_risers(cands, {"gaming": 2.0})) == 1


def test_inputs_not_mutated_or_reordered():
    cands = [_cand("a", "gaming", "PK", 5.0), _cand("b", "gaming", "PK", 9.0)]
    out = surface_regional_risers(cands)
    assert [c.handle for c in cands] == ["a", "b"]
    assert [c.handle for c in out] == ["b", "a"]
