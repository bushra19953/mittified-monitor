"""Tests for friction.py (task 54) — the two-way beef gate."""

from conftest import make_comment
from s06_comments.friction import verify_two_way_friction


def _targeting_side(entity, n=4):
    return [
        make_comment(f"@{entity} fake hai, suboot dikhao", comment_id=f"s{i}")
        for i in range(n)
    ]


def _praise_side(n=4):
    return [make_comment("nice video", comment_id=f"p{i}") for i in range(n)]


def test_verified_both_sides_target():
    verdict = verify_two_way_friction(
        _targeting_side("beta_creator"), _targeting_side("alpha_creator"),
        "alpha_creator", "beta_creator")
    assert verdict.verdict == "verified"
    assert verdict.is_beef_real is True
    assert verdict.blocked_reason == ""
    assert verdict.side_a_targeting == 4
    assert verdict.side_b_targeting == 4


def test_one_sided_is_not_a_beef():
    verdict = verify_two_way_friction(
        _targeting_side("beta_creator"), _praise_side(),
        "alpha_creator", "beta_creator")
    assert verdict.verdict == "one_sided"
    assert verdict.is_beef_real is False
    assert "ONE_SIDED_FRICTION" in verdict.blocked_reason


def test_silence_both_sides_unverified():
    verdict = verify_two_way_friction(
        _praise_side(), _praise_side(), "alpha_creator", "beta_creator")
    assert verdict.verdict == "unverified"
    assert verdict.is_beef_real is False
    assert "INSUFFICIENT_EVIDENCE" in verdict.blocked_reason


def test_random_mentions_do_not_count_as_targeting():
    # @someone_else mentions in A's section are not targeting B.
    side_a = [make_comment("@random_fan nice video", comment_id=f"r{i}")
              for i in range(5)]
    verdict = verify_two_way_friction(
        side_a, _targeting_side("alpha_creator"),
        "alpha_creator", "beta_creator")
    assert verdict.verdict == "one_sided"
    assert verdict.side_a_targeting == 0


def test_exact_threshold_verifies():
    verdict = verify_two_way_friction(
        _targeting_side("beta_creator", n=3),
        _targeting_side("alpha_creator", n=3),
        "alpha_creator", "beta_creator")
    assert verdict.verdict == "verified"


def test_below_threshold_does_not_verify():
    verdict = verify_two_way_friction(
        _targeting_side("beta_creator", n=2),
        _targeting_side("alpha_creator", n=3),
        "alpha_creator", "beta_creator")
    assert verdict.verdict == "one_sided"
