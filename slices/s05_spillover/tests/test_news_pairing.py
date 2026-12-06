"""Tests for task 42 — news / FIR / court / TV pairing."""

import json
import os
import tempfile

from s05_spillover.tests.helpers import ROSTER, load_packets
from s05_spillover.news_pairing import DEFAULT_DESKS, desk_kind_for_packet, load_desks, pair_with_news


def test_default_desks_cover_pk_in_and_fir_court():
    kinds = {d.kind for d in load_desks()}
    assert {"news", "tv", "fir", "court"} <= kinds
    regions = {d.region for d in load_desks()}
    assert {"pk", "in"} <= regions


def test_load_desks_missing_file_falls_back_to_defaults():
    assert len(load_desks("/nonexistent/desks.json")) == len(DEFAULT_DESKS)


def test_load_desks_merges_operator_file():
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump({"my_tv": {"kind": "tv", "region": "pk", "notes": "operator desk"}}, f)
        path = f.name
    try:
        desks = load_desks(path)
        assert any(d.desk_id == "my_tv" and d.kind == "tv" for d in desks)
        assert len(desks) == len(DEFAULT_DESKS) + 1
    finally:
        os.unlink(path)


def test_load_desks_malformed_file_falls_back():
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        f.write("{not json")
        path = f.name
    try:
        assert len(load_desks(path)) == len(DEFAULT_DESKS)
    finally:
        os.unlink(path)


def test_pairing_finds_fir_court_tv_but_not_weather():
    creators = [p for p in load_packets("feed_packets.json") if p.packet_id == "pkt-yt-001"]
    news = load_packets("news_packets.json")
    pairs = pair_with_news(creators, news, entity_roster=ROSTER)
    assert len(pairs) == 3
    assert {p.pair_kind for p in pairs} == {"fir", "court", "tv"}
    assert all(p.creator_packet_id == "pkt-yt-001" for p in pairs)
    assert all(p.shared_entities == ROSTER for p in pairs)
    assert all(p.news_packet_id != "pkt-news-004" for p in pairs)  # weather: no entities
    fir = next(p for p in pairs if p.pair_kind == "fir")
    assert fir.time_gap_hours == 2.0  # 10:00 -> 12:00


def test_pairing_full_run_pairs_every_matching_creator_packet():
    creators = load_packets("feed_packets.json")
    news = load_packets("news_packets.json")
    pairs = pair_with_news(creators, news, entity_roster=ROSTER)
    # 8 creator packets match the roster x 3 matching news packets.
    assert len(pairs) == 24


def test_pairing_respects_time_window():
    creators = [p for p in load_packets("feed_packets.json") if p.packet_id == "pkt-yt-001"]
    news = load_packets("news_packets.json")
    assert pair_with_news(creators, news, entity_roster=ROSTER, window_hours=1.0) == []


def test_pairing_without_roster_uses_token_overlap():
    creators = [p for p in load_packets("feed_packets.json") if p.packet_id == "pkt-yt-001"]
    news = load_packets("news_packets.json")
    pairs = pair_with_news(creators, news, min_jaccard=0.1)
    # Token overlap pairs the same 3 news packets; shared_entities is empty.
    assert len(pairs) == 3
    assert all(p.shared_entities == [] for p in pairs)


def test_desk_kind_prefers_notice_kind_metric():
    news = load_packets("news_packets.json")
    desks = load_desks()
    assert desk_kind_for_packet(news[0], desks) == "fir"   # metrics notice_kind
    assert desk_kind_for_packet(news[2], desks) == "tv"    # desk_id in_tv_desk
