"""Tests for skepticism.py (SOP task 68)."""

from s07_gates.skepticism import analyze_comments, apply_skepticism


def test_empty_comments_neutral():
    r = analyze_comments([], views=500_000)
    assert r.weight == 1.0
    assert not r.manufactured_bait
    assert r.total_comments == 0


def test_dominant_skepticism_with_view_spike_is_bait():
    comments = ["fake", "scripted drama", "yeh sab fake hai", "prank hai"]
    r = analyze_comments(comments, views=200_000)
    assert r.skepticism_share == 1.0
    assert r.manufactured_bait
    assert r.weight == 0.10  # floored


def test_half_skeptical_at_spike_is_bait():
    comments = ["fake video", "great content", "scripted", "loved it"]
    r = analyze_comments(comments, views=150_000)
    assert r.skepticism_share == 0.5
    assert r.manufactured_bait
    assert r.weight == 0.5


def test_skepticism_without_spike_downweights_but_not_bait():
    comments = ["fake", "fake", "fake", "nice"]
    r = analyze_comments(comments, views=1_000)
    assert r.skepticism_share == 0.75
    assert not r.manufactured_bait
    assert r.weight == 0.25


def test_no_skepticism_full_weight():
    comments = ["great video", "loved the editing", "more please"]
    r = analyze_comments(comments, views=500_000)
    assert r.skepticism_share == 0.0
    assert r.weight == 1.0
    assert not r.manufactured_bait


def test_proof_demands_counted_separately():
    comments = ["suboot do", "proof?", "full clip dikhao", "nice video"]
    r = analyze_comments(comments, views=10_000)
    assert r.proof_demand_share == 0.75
    assert r.skepticism_share == 0.0  # proof demands are doubt, not pushback
    assert r.weight == 1.0


def test_roman_urdu_variants_match():
    comments = ["yeh fek hai", "saboot kahan hai", "jhoota drama"]
    r = analyze_comments(comments, views=10_000)
    # "fek" -> "fake", "jhoota" is a listed phrase; "saboot" -> "suboot"
    assert r.skepticism_share == 2 / 3
    assert r.proof_demand_share == 1 / 3


def test_apply_skepticism_multiplies_score():
    r = analyze_comments(["fake", "great"], views=10_000)
    adjusted, report = apply_skepticism(80.0, r)
    assert adjusted == 40.0
    assert report is r
