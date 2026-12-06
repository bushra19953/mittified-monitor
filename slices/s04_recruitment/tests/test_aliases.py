"""Tests for task 35 — cross-platform identity aliases, one canonical node."""

from fixtures import node
from recruitment.aliases import AliasIndex, normalise_handle


def test_normalise_handle():
    assert normalise_handle("  @Fixture_Alpha ") == "fixture_alpha"
    assert normalise_handle("") == ""


def test_register_and_resolve_all_platforms():
    idx = AliasIndex()
    n = node(
        "n1",
        "Fixture Alpha",
        aliases={
            "youtube": "@FixtureAlpha",
            "instagram": "fixture.alpha",
            "x": "fixture_alpha",
            "tiktok": "@fixturealpha",
        },
    )
    idx.register(n)
    assert idx.resolve("youtube", "@fixturealpha") == "n1"
    assert idx.resolve("instagram", "Fixture.Alpha") == "n1"
    assert idx.resolve("x", "fixture_alpha") == "n1"
    assert idx.resolve("tiktok", "fixturealpha") == "n1"
    assert idx.resolve("facebook", "fixturealpha") is None


def test_resolve_unknown_handle_is_none():
    assert AliasIndex().resolve("youtube", "fixture_ghost") is None


def test_fan_out_lists_all_linked_surfaces_spiked_first():
    idx = AliasIndex()
    n = node(
        "n1",
        "Fixture Alpha",
        aliases={"youtube": "a", "instagram": "a", "x": "a", "tiktok": "a"},
    )
    idx.register(n)
    assert idx.fan_out("n1", "x") == ["x", "instagram", "tiktok", "youtube"]
    assert idx.fan_out("n1") == ["instagram", "tiktok", "x", "youtube"]


def test_fan_out_unknown_node_is_empty():
    assert AliasIndex().fan_out("fixture_ghost") == []


def test_first_registration_wins_on_handle_conflict():
    idx = AliasIndex()
    idx.register(node("n1", "Fixture One", aliases={"youtube": "shared_handle"}))
    idx.register(node("n2", "Fixture Two", aliases={"youtube": "shared_handle"}))
    assert idx.resolve("youtube", "shared_handle") == "n1"


def test_merge_nodes_unions_aliases_and_takes_maxima():
    idx = AliasIndex()
    primary = node(
        "n1",
        "Fixture Alpha",
        subscribers=10_000,
        baseline=5_000,
        state="cold",
        aliases={"youtube": "alpha"},
        last_seen_days_ago=2,
    )
    duplicate = node(
        "n2",
        "Fixture Alpha Alt",
        subscribers=25_000,
        baseline=9_000,
        state="active",
        aliases={"instagram": "alpha_ig", "youtube": "alpha_dup"},
        last_seen_days_ago=0,
    )
    merged = idx.merge_nodes(primary, duplicate)
    assert merged.node_id == "n1"
    assert merged.canonical_name == "Fixture Alpha"
    assert merged.aliases["youtube"] == "alpha"  # primary wins conflicts
    assert merged.aliases["instagram"] == "alpha_ig"
    assert merged.subscribers == 25_000
    assert merged.baseline_median_views == 9_000
    assert merged.state == "active"
    # inputs untouched
    assert primary.aliases == {"youtube": "alpha"}
    assert duplicate.subscribers == 25_000


# --- task 35: spike re-prioritisation -----------------------------------------

def test_reprioritise_surfaces_moves_fan_out_first():
    from recruitment.aliases import reprioritise_surfaces

    assert reprioritise_surfaces(
        ["x", "instagram", "youtube"],
        ["facebook", "tiktok", "youtube", "instagram"]) == [
            "instagram", "youtube", "facebook", "tiktok"]
    # No fan-out match: order untouched.
    assert reprioritise_surfaces(
        ["news"], ["youtube", "instagram"]) == ["youtube", "instagram"]
    # Already first: unchanged.
    assert reprioritise_surfaces(
        ["youtube"], ["youtube", "instagram"]) == ["youtube", "instagram"]
