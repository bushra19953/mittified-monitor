"""Tests for entities.py (FIX 1: populate metrics.entities so clustering works).

All handles, outlets and phrases are invented fixtures; no network,
no real data. The real-store FWICE proof lives in the fix report, not here.
"""

from mittified_monitor.core.models import AssetPacket

from s03_graph.entities import (
    enrich_packets,
    extract_entities,
    mine_recurring_phrases,
)


def _packet(packet_id, handle="Fixture Outlet", text="", platform="news", **kw):
    return AssetPacket(
        packet_id=packet_id,
        source_url=f"https://example.invalid/{packet_id}",
        captured_at="2026-12-06T00:00:00+00:00",
        creator_handle=handle,
        platform=platform,
        kind="post",
        text=text,
        **kw,
    )


# --- extract_entities: per-packet sources ------------------------------------

def test_handle_becomes_entity_key():
    assert extract_entities("", creator_handle="Open Fixture") == ["openfixture"]


def test_url_handle_reduces_to_host():
    assert extract_entities("", creator_handle="https://www.fixture-news.example/") == [
        "fixturenewsexample"
    ]


def test_mention_and_credit_names_extracted():
    ents = extract_entities(
        "Great chat with @beta_fixture today",
        creator_handle="alpha_fixture",
        description="New episode ft. Gamma Fixture",
    )
    assert "alphafixture" in ents
    assert "betafixture" in ents
    assert "gammafixture" in ents


def test_acronym_extracted_shouting_excluded():
    ents = extract_entities(
        "ZORP seeks blanket ban amid row - BREAKING LIVE",
        creator_handle="Fixture Outlet",
    )
    assert "zorp" in ents
    assert "breaking" not in ents
    assert "live" not in ents


def test_quoted_phrase_extracted():
    ents = extract_entities(
        "After 'River Stone Saga' controversy, ZORP seeks a ban",
        creator_handle="Fixture Outlet",
    )
    assert "riverstonesaga" in ents


def test_empty_packet_only_yields_handle():
    assert extract_entities("", creator_handle="") == []


def test_entities_sorted_and_deduped():
    ents = extract_entities(
        "ZORP and @zorp_fixture talk ZORP", creator_handle="Zorp Fixture"
    )
    assert ents == sorted(set(ents))
    assert ents.count("zorp") == 1


# --- mine_recurring_phrases ----------------------------------------------------

def test_recurring_bigram_needs_two_docs():
    packets = [
        _packet("p1", text="ZORP flags river stone shows on video"),
        _packet("p2", text="ZORP flags river stone shows again"),
        _packet("p3", text="A one-off moon garden story here"),
    ]
    mined = mine_recurring_phrases(packets)
    assert ("river", "stone") in mined
    assert mined[("river", "stone")] == 2
    assert ("moon", "garden") not in mined


def test_recurring_phrase_ceiling_drops_wallpaper():
    # 100 packets all saying the same standing phrase: above the ceiling.
    packets = [_packet(f"p{i}", text="Daily chronicle of the north wind") for i in range(100)]
    mined = mine_recurring_phrases(packets)
    assert ("north", "wind") not in mined


def test_generic_platform_tokens_never_mine():
    packets = [
        _packet("p1", text="ZORP flags river stone shows on youtube"),
        _packet("p2", text="ZORP flags river stone shows on youtube"),
    ]
    mined = mine_recurring_phrases(packets)
    assert all("youtube" not in gram for gram in mined)
    assert ("river", "stone") in mined


# --- enrich_packets ------------------------------------------------------------

def test_enrich_populates_entities_and_keeps_existing():
    packets = [
        _packet("p1", text="ZORP flags river stone shows", metrics={"entities": ["keptentity"], "description": "Notes"}),
        _packet("p2", text="ZORP flags river stone shows again"),
    ]
    out = enrich_packets(packets)
    assert "keptentity" in out[0].metrics["entities"]
    assert "riverstone" in out[0].metrics["entities"]
    assert "riverstone" in out[1].metrics["entities"]
    assert "zorp" in out[0].metrics["entities"]
    assert out[0].metrics["entities"] == sorted(out[0].metrics["entities"])


def test_enrich_does_not_mutate_inputs():
    packets = [_packet("p1", text="ZORP flags river stone shows")]
    before = dict(packets[0].metrics)
    enrich_packets(packets)
    assert packets[0].metrics == before
    assert "entities" not in packets[0].metrics


def test_enrich_singleton_phrase_gets_no_phrase_entity():
    packets = [_packet("p1", text="A one-off moon garden story here",
                      platform="youtube")]
    out = enrich_packets(packets)
    assert "moongarden" not in out[0].metrics["entities"]
    # ... but the handle still yields an entity on a creator platform.
    assert "fixtureoutlet" in out[0].metrics["entities"]


def test_enrich_empty_list():
    assert enrich_packets([]) == []


def test_enrich_never_stores_at_or_hash_prefixed_keys():
    # A stray "@" token next to a handle must not join into a phrase key,
    # while a real @mention is still extracted as a clean key.
    packets = [
        _packet("p1", text="Follow @ pubgmpk for river stone shows", platform="youtube"),
        _packet("p2", text="Follow @ pubgmpk for river stone shows", platform="youtube"),
        _packet("p3", text="Follow @pubgmpk for river stone shows", platform="youtube"),
    ]
    out = enrich_packets(packets)
    for p in out:
        assert all(not e.startswith(("@", "#")) for e in p.metrics["entities"])
    assert "pubgmpk" in out[2].metrics["entities"]  # the mention itself survives


def test_enrich_drops_show_name_concentrated_in_two_handles():
    # One show's name recurs across 5 packets from just 2 handles: source
    # vocabulary, not a story — dropped even though df is below the ceiling.
    packets = [
        _packet(f"p{i}", handle=("Show Alpha" if i % 2 else "Show Beta"),
                text=f"ZORP episode {i} about a different topic each time")
        for i in range(5)
    ]
    out = enrich_packets(packets)
    assert all("zorp" not in p.metrics["entities"] for p in out)


def test_enrich_keeps_cross_source_story_entity():
    # The same acronym across 5 packets from 5 distinct outlets: a story.
    # (max_doc_fraction=1.0 lifts the small-corpus ceiling so the shared
    # bigram is minable at this size; the production default is 0.025.)
    packets = [
        _packet(f"p{i}", handle=f"Outlet {i}",
                text="ZORP seeks a ban on river stone shows")
        for i in range(5)
    ]
    out = enrich_packets(packets, max_doc_fraction=1.0)
    assert all("zorp" in p.metrics["entities"] for p in out)
    assert all("riverstone" in p.metrics["entities"] for p in out)


def test_enrich_keeps_small_two_handle_story():
    # A 2-packet, 2-handle story is below the concentration floor: kept.
    packets = [
        _packet("p1", handle="Outlet One", text="ZORP flags river stone shows"),
        _packet("p2", handle="Outlet Two", text="ZORP flags river stone shows"),
    ]
    out = enrich_packets(packets)
    assert all("zorp" in p.metrics["entities"] for p in out)


def test_enrich_drops_outlet_handle_for_news_keeps_it_for_youtube():
    # Same outlet handle, different stories: the outlet key must not
    # merge news packets. A creator platform keeps its handle key.
    news = [
        _packet("n1", handle="Fixture Daily", text="ZORP flags river stone shows"),
        _packet("n2", handle="Fixture Daily", text="Moon garden festival opens"),
    ]
    out_news = enrich_packets(news)
    assert all("fixturedaily" not in p.metrics["entities"] for p in out_news)
    assert "zorp" in out_news[0].metrics["entities"]
    tube = [_packet("y1", handle="Fixture Channel", platform="youtube",
                   text="ZORP flags river stone shows")]
    out_tube = enrich_packets(tube)
    assert "fixturechannel" in out_tube[0].metrics["entities"]
