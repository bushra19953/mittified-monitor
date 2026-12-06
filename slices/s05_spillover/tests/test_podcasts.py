"""Tests for task 46 — podcasts as high-yield sources."""

import os

from s05_spillover.podcasts import (
    extract_claims,
    identify_podcast_packets,
    is_podcast_packet,
    podcast_adapter,
)
from s05_spillover.tests.helpers import ROSTER, load_packets


def _podcast_fixture_bytes():
    fixture = os.path.join(
        os.path.dirname(__file__), "..", "..", "s02_sweep", "fixtures",
        "sample_podcast_rss.xml")
    with open(fixture, "rb") as f:
        return f.read()


def test_identify_podcast_packets():
    packets = load_packets("feed_packets.json") + load_packets("podcast_packets.json")
    found = identify_podcast_packets(packets)
    assert {p.packet_id for p in found} == {"pkt-pod-001", "pkt-pod-002"}
    assert is_podcast_packet(load_packets("feed_packets.json")[2]) is False


def test_extract_claims_only_verb_plus_entity_sentences():
    packet = [p for p in load_packets("podcast_packets.json")
              if p.packet_id == "pkt-pod-001"][0]
    claims = extract_claims(packet, ROSTER)
    # Only "Creator Alpha revealed that Rival Gamma copied his format."
    # has both a claim verb and roster entities. "He said..." and
    # "he admitted..." name nobody, so they are not claims.
    assert len(claims) == 1
    claim = claims[0]
    assert claim.entities == ["Creator Alpha", "Rival Gamma"]
    assert claim.spillover_expected is True  # two entities = a clash
    assert claim.spillover_surfaces == ["instagram", "tiktok", "x"]
    assert claim.podcast_url == packet.source_url
    assert claim.claim_id == "pkt-pod-001-claim-0"


def test_extract_claims_no_claims_without_verbs_or_entities():
    packet = [p for p in load_packets("podcast_packets.json")
              if p.packet_id == "pkt-pod-002"][0]
    assert extract_claims(packet, ROSTER) == []


def test_extract_claims_never_invents_entities():
    packet = [p for p in load_packets("podcast_packets.json")
              if p.packet_id == "pkt-pod-001"][0]
    claims = extract_claims(packet, [])
    assert claims == []  # no roster, no claims


def test_is_podcast_packet_accepts_plural_platform():
    """RSS adapter tags podcast-surface packets platform='podcasts'."""
    from mittified_monitor.core.models import AssetPacket

    packet = AssetPacket(
        packet_id="pkt-rss-pod", source_url="https://www.example.com/ep",
        captured_at="2026-12-01T08:00:00+00:00",
        creator_handle="creator_alpha", platform="podcasts",
        kind="podcast", text="Creator Alpha revealed something")
    assert is_podcast_packet(packet) is True


def test_podcast_adapter_uses_podcasts_surface():
    """Factory builds an RssAdapter on surface='podcasts' (no network)."""
    adapter = podcast_adapter("https://www.example.com/podcasts/feed")
    assert adapter.surface == "podcasts"
    assert adapter.feed_url == "https://www.example.com/podcasts/feed"


def test_rss_podcast_feed_end_to_end_offline():
    """Fixture RSS bytes -> podcast packets -> claim extraction.

    The whole live path (RssAdapter surface='podcasts', identify, claims)
    runs on fixture bytes only: 3 podcast packets, and the first episode
    title is a claim sentence naming both roster entities.
    """
    from s02_sweep.rss import RssAdapter

    adapter = RssAdapter(
        "https://www.example.com/podcasts/creator-alpha",
        surface="podcasts",
        opener=lambda url: _podcast_fixture_bytes(),
        sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch(now="2026-12-01T08:00:00+00:00")
    found = identify_podcast_packets(packets)
    assert len(found) == 4
    assert all(is_podcast_packet(p) for p in found)
    # Attribution is complete on all three, so none would be blocked.
    assert all(p.creator_handle for p in found)
    claims = extract_claims(found[0], ROSTER)
    assert len(claims) == 1
    assert claims[0].entities == ["Creator Alpha", "Rival Gamma"]
    assert claims[0].spillover_expected is True
    assert claims[0].spillover_surfaces == ["instagram", "tiktok", "x"]
