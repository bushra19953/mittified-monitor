"""Tests for discovery.py — tasks 23 (discovery surfaces) and 24 (40%
bandwidth reservation for rising creators / starved biomes)."""

import pytest
from s03_graph.discovery import (
    Candidate,
    DiscoveryBudget,
    discover_candidates,
    extract_description_credits,
    extract_mentions,
    extract_news_tags,
    extract_pinned_comment_mentions,
)


def test_extract_mentions_skips_emails():
    text = "shoutout to @creator_alpha_fixture and @rising_beats_fixture, email x@y.com"
    assert extract_mentions(text) == ["@creator_alpha_fixture", "@rising_beats_fixture"]


def test_extract_mentions_dedupes_and_ignores_bad_handles():
    text = "@alpha @alpha @.bad @good_handle"
    assert extract_mentions(text) == ["@alpha", "@good_handle"]
    # NOTE: "@a-b" is not a valid handle shape; the regex takes the longest
    # valid prefix ("@a"). Callers that need strict handles should validate
    # candidates against a known-handle list before recruiting (task 23).


def test_extract_description_credits():
    desc = (
        "New episode out now\n"
        "ft. @rising_beats_fixture\n"
        "Guest: Podcast Desk\n"
        "Thanks to everyone watching at home"  # no credit marker: ignored
    )
    assert extract_description_credits(desc) == ["@rising_beats_fixture", "Podcast Desk"]


def test_extract_pinned_comment_mentions():
    assert extract_pinned_comment_mentions(
        "full clip when @creator_alpha_fixture replies?") == ["@creator_alpha_fixture"]


def test_extract_news_tags():
    assert extract_news_tags(["  FIR Update ", "FIR Update", ""]) == ["FIR Update"]


def test_discover_candidates_first_source_wins_and_dedupes():
    found = discover_candidates(
        mentions_text="see @creator_alpha_fixture",
        description_text="ft. @creator_alpha_fixture",
        pinned_comment_text="ask @podcast_desk_fixture",
        news_tags=["Podcast Desk"],
        source_url="https://example.invalid/packet/1",
    )
    by_name = {c.name: c for c in found}
    assert by_name["@creator_alpha_fixture"].source == "mention"
    assert by_name["@podcast_desk_fixture"].source == "pinned_comment"
    assert by_name["Podcast Desk"].source == "news_tag"
    assert len(found) == 3


def test_candidate_is_rising_by_subs_or_biome():
    assert Candidate(name="@a", source="mention", subscribers=15_000).is_rising()
    assert Candidate(name="@b", source="mention", subscribers=200_000).is_rising()
    assert not Candidate(name="@c", source="mention", subscribers=200_001).is_rising()
    assert Candidate(name="@d", source="mention", subscribers=5_000, biome="rap").is_rising()
    assert Candidate(name="@e", source="mention", subscribers=5_000, biome="PMGC").is_rising()
    assert not Candidate(name="@f", source="mention", subscribers=5_000).is_rising()


def test_budget_reserves_40_percent_for_rising():
    budget = DiscoveryBudget()
    alloc = budget.allocate(10, core_candidates=[f"core{i}" for i in range(8)],
                            rising_candidates=[f"rise{i}" for i in range(6)])
    assert len(alloc.core) == 6
    assert len(alloc.rising) == 4
    assert alloc.reserved_unused == 0


def test_budget_reserved_slots_never_go_to_stale_core():
    budget = DiscoveryBudget()
    alloc = budget.allocate(10, core_candidates=[f"core{i}" for i in range(8)],
                            rising_candidates=["only_one"])
    assert len(alloc.core) == 6  # core does NOT absorb the 3 unused reserved slots
    assert len(alloc.rising) == 1
    assert alloc.reserved_unused == 3
    assert alloc.total_slots == 10


def test_budget_rejects_bad_inputs():
    budget = DiscoveryBudget()
    with pytest.raises(ValueError):
        budget.allocate(-1, [], [])
    with pytest.raises(ValueError):
        DiscoveryBudget(reserved_fraction=1.5)


# --- task 24: run_discovery_cycle honours the reservation in a real cycle ----

def _pkt(packet_id, handle, text, subs=0, biome=""):
    return {
        "packet_id": packet_id,
        "source_url": f"https://example.invalid/{packet_id}",
        "captured_at": "2026-12-06T08:00:00+00:00",
        "creator_handle": handle,
        "platform": "youtube",
        "kind": "post",
        "text": text,
        "metrics": {"subscribers": subs, "biome": biome},
    }


def test_run_discovery_cycle_holds_reserved_slots_back(tmp_path):
    from s03_graph.discovery import run_discovery_cycle

    # 6 stale-loop creators (5M subs each) mention each other, plus one
    # rising creator (50k subs). 10 slots -> 4 reserved / 6 core.
    packets = []
    for i in range(6):
        nxt = (i + 1) % 6
        packets.append(_pkt(f"p{i}", f"@stale_{i}",
                            f"Shoutout to @stale_{nxt} and @rising_star",
                            subs=5_000_000))
    packets.append(_pkt("p6", "@rising_star",
                        "Thanks @stale_0 for the feature", subs=50_000))
    report = run_discovery_cycle(packets, total_slots=10,
                                 base=str(tmp_path))
    # Core got exactly its 6 slots; the 3 unspent reserved slots were NOT
    # handed to the stale loop.
    assert report["core_queued"] == 6
    assert report["rising_queued"] == 1
    assert report["reserved_unused"] == 3
    assert report["total_candidates"] == 7
    from mittified_monitor.core.store import JsonlStore
    rows = JsonlStore("discovery_candidates", base=str(tmp_path)).read_all()
    assert len(rows) == 7
    assert {r["slot"] for r in rows} == {"core", "rising"}
    assert [r["name"] for r in rows if r["slot"] == "rising"] == ["@rising_star"]


def test_run_discovery_cycle_starved_biome_counts_as_rising(tmp_path):
    from s03_graph.discovery import run_discovery_cycle

    packets = [
        _pkt("p0", "@host", "New podcast ep ft. @podcast_desk", subs=0),
        _pkt("p1", "@podcast_desk", "Clip from the show", subs=0, biome="podcasts"),
    ]
    report = run_discovery_cycle(packets, total_slots=10, base=str(tmp_path))
    # @podcast_desk is rising via the starved biome even with unknown subs.
    assert report["rising_queued"] == 1
    assert report["reserved_unused"] == 3
