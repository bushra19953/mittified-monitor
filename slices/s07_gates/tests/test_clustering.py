"""Tests for clustering.py (SOP tasks 61, 63, 64)."""

from s07_gates.clustering import (
    _effective_date,
    _parse_ts,
    apply_receipt_stamp,
    cluster_packets,
    collapse_duplicates,
    content_tokens,
    earliest_receipt,
    packet_entities,
    transcript_overlap,
)
from tests.helpers import lead, pkt


def test_shared_entity_within_window_clusters():
    a = pkt("p1", "CreatorAlpha responds to CreatorBeta", ["CreatorAlpha", "CreatorBeta"])
    b = pkt(
        "p2",
        "CreatorBeta replies to CreatorAlpha",
        ["CreatorAlpha", "CreatorBeta"],
        at="2026-12-01T20:00:00+00:00",
        platform="instagram",
        handle="CreatorBeta",
    )
    clusters = cluster_packets([a, b])
    assert len(clusters) == 1
    assert set(clusters[0].packet_ids) == {"p1", "p2"}
    assert clusters[0].entities == ["creatoralpha", "creatorbeta"]


def test_no_shared_entity_never_clusters():
    a = pkt("p1", "CreatorAlpha solo vlog", ["CreatorAlpha"])
    b = pkt("p2", "CreatorGamma gaming stream", ["CreatorGamma"], handle="CreatorGamma")
    clusters = cluster_packets([a, b])
    assert len(clusters) == 2


def test_same_entity_far_apart_in_time_stays_split():
    a = pkt("p1", "CreatorAlpha post", ["CreatorAlpha"])
    b = pkt(
        "p2",
        "CreatorAlpha post ten days later",
        ["CreatorAlpha"],
        at="2026-12-11T10:00:00+00:00",
    )
    clusters = cluster_packets([a, b])
    assert len(clusters) == 2


def test_time_window_boundary():
    a = pkt("p1", "CreatorAlpha post", ["CreatorAlpha"])
    inside = pkt(
        "p2", "CreatorAlpha follow up", ["CreatorAlpha"], at="2026-12-04T09:00:00+00:00"
    )  # 71h later: inside the 72h window
    outside = pkt(
        "p3", "CreatorAlpha later", ["CreatorAlpha"], at="2026-12-07T10:00:00+00:00"
    )  # 73h after p2 and 144h after p1: outside the window from both
    clusters = cluster_packets([a, inside, outside])
    assert len(clusters) == 2
    together = next(c for c in clusters if "p1" in c.packet_ids)
    assert "p2" in together.packet_ids
    assert "p3" not in together.packet_ids


def test_entity_spelling_variants_cluster_together():
    a = pkt("p1", "post", ["Creator Alpha"])
    b = pkt("p2", "post", ["creatoralpha"], handle="CreatorBeta")
    clusters = cluster_packets([a, b])
    assert len(clusters) == 1
    assert clusters[0].entities == ["creatoralpha"]


def test_packet_without_entities_is_singleton():
    # FIX 2 supersedes the old entity-first reading of this case: two
    # entity-less packets with IDENTICAL text on the same day now cluster
    # via the text fallback (that is the point of the fix). What still
    # stays split is unrelated text on the same day.
    a = pkt("p1", "CreatorAlpha solo vlog about hiking trails", [])
    b = pkt("p2", "CreatorGamma gaming stream about racing cars", [], handle="CreatorGamma")
    clusters = cluster_packets([a, b])
    assert len(clusters) == 2


def test_identical_text_without_entities_clusters_via_fallback():
    a = pkt("p1", "some random text with no entities", [])
    b = pkt("p2", "some random text with no entities", [], handle="CreatorBeta")
    clusters = cluster_packets([a, b])
    assert len(clusters) == 1
    assert set(clusters[0].packet_ids) == {"p1", "p2"}


def test_identical_text_far_apart_in_published_time_stays_split():
    a = pkt(
        "p1",
        "some random text with no entities",
        [],
        metrics={"published": "2026-12-01T10:00:00+00:00"},
    )
    b = pkt(
        "p2",
        "some random text with no entities",
        [],
        handle="CreatorBeta",
        metrics={"published": "2026-12-11T10:00:00+00:00"},
    )
    clusters = cluster_packets([a, b])
    assert len(clusters) == 2


def test_transcript_overlap():
    assert transcript_overlap("alpha beta gamma", "alpha beta gamma") == 1.0
    assert transcript_overlap("alpha beta", "gamma delta") == 0.0
    assert transcript_overlap("alpha beta gamma", "alpha beta delta") == 0.5
    assert transcript_overlap("", "alpha") == 0.0


def test_collapse_duplicates_keeps_earliest_origin():
    origin = pkt(
        "p1",
        "CreatorAlpha addresses the controversy in detail tonight",
        ["CreatorAlpha"],
    )
    reupload = pkt(
        "p2",
        "CreatorAlpha addresses the controversy in detail tonight reupload",
        ["CreatorAlpha"],
        at="2026-12-01T14:00:00+00:00",
        handle="ChannelDelta",
    )
    mirror = pkt(
        "p3",
        "reaction to CreatorAlpha addresses the controversy in detail tonight",
        ["CreatorAlpha"],
        at="2026-12-01T18:00:00+00:00",
        handle="ChannelDelta",
    )
    distinct = pkt(
        "p4",
        "CreatorBeta talks about cricket match results today",
        ["CreatorBeta"],
        at="2026-12-01T19:00:00+00:00",
        handle="CreatorBeta",
    )
    result = collapse_duplicates([origin, reupload, mirror, distinct])
    assert result.origin_packet_id == "p1"
    assert result.duplicate_of["p2"] == "p1"
    assert result.duplicate_of["p3"] == "p1"
    assert "p4" not in result.duplicate_of
    assert result.dropped_packet_ids == ["p2", "p3"]


def test_collapse_duplicates_empty():
    result = collapse_duplicates([])
    assert result.origin_packet_id == ""


def test_earliest_receipt_picks_origin_not_mirror():
    origin = pkt("p1", "original clip", ["CreatorAlpha"], at="2026-12-01T10:00:00+00:00")
    mirror = pkt(
        "p2",
        "original clip reupload",
        ["CreatorAlpha"],
        at="2026-12-01T12:00:00+00:00",
        handle="ChannelDelta",
    )
    # list given out of order on purpose
    at, url = earliest_receipt([mirror, origin])
    assert at == "2026-12-01T10:00:00+00:00"
    assert url == "https://example.test/watch/p1"


def test_apply_receipt_stamp_sets_lead_fields():
    origin = pkt("p1", "original clip", ["CreatorAlpha"])
    mirror = pkt(
        "p2",
        "original clip reupload",
        ["CreatorAlpha"],
        at="2026-12-01T15:00:00+00:00",
        handle="ChannelDelta",
    )
    ld = lead()
    apply_receipt_stamp(ld, [mirror, origin])
    assert ld.earliest_receipt_at == "2026-12-01T10:00:00+00:00"
    assert ld.earliest_receipt_url == "https://example.test/watch/p1"


def test_packet_entities_from_vocab_fallback():
    p = pkt("p1", "creatoralpha and creatorbeta argue", [])
    ents = packet_entities(p, entity_vocab={"creatoralpha", "creatorbeta"})
    assert ents == {"creatoralpha", "creatorbeta"}


# ---- FIX 2: text fallback when entity sets are empty -------------------
# All fixtures below are fictional: invented outlets, councils, shows and
# handles. No real personal data, no network.


def test_fallback_merges_same_event_news_without_entities():
    # RFC-2822 published on one, ISO on the other, one day apart.
    # Overlap 0.533, 8 shared content tokens (measured with the helper).
    a = pkt(
        "n1",
        "Film Council seeks ban on Riverland shows on StreamHub amid drama row",
        [],
        platform="news",
        handle="North Chronicle",
        metrics={"published": "Thu, 03 Dec 2026 06:41:12 GMT"},
    )
    b = pkt(
        "n2",
        "Film body flags 70 Riverland shows on StreamHub seeks fresh curbs amid drama row",
        [],
        platform="news",
        handle="River Valley Times",
        metrics={"published": "2026-12-04T05:18:36+00:00"},
    )
    clusters = cluster_packets([a, b])
    assert len(clusters) == 1
    assert set(clusters[0].packet_ids) == {"n1", "n2"}


def test_fallback_gap_over_two_days_stays_split():
    a = pkt(
        "n1",
        "Film Council seeks ban on Riverland shows on StreamHub amid drama row",
        [],
        platform="news",
        handle="North Chronicle",
        metrics={"published": "2026-12-03T06:41:12+00:00"},
    )
    b = pkt(
        "n2",
        "Film body flags 70 Riverland shows on StreamHub seeks fresh curbs amid drama row",
        [],
        platform="news",
        handle="River Valley Times",
        metrics={"published": "2026-12-08T05:18:36+00:00"},
    )
    clusters = cluster_packets([a, b])
    assert len(clusters) == 2


def test_fallback_below_overlap_threshold_stays_split():
    # 7 shared content tokens but overlap 0.241 < 0.25 (measured): the
    # threshold, not the token count, is what blocks this pair.
    a = pkt(
        "n1",
        "Riverland shows StreamHub ban debate continues as council meets producers actors writers directors over funding rules today morning",
        [],
        platform="news",
        handle="North Chronicle",
        metrics={"published": "2026-12-03T06:41:12+00:00"},
    )
    b = pkt(
        "n2",
        "Riverland shows StreamHub ban hearing opens as judges hear lawyers witnesses experts officials over evidence filings today evening",
        [],
        platform="news",
        handle="River Valley Times",
        metrics={"published": "2026-12-04T05:18:36+00:00"},
    )
    assert transcript_overlap(a.text, b.text) < 0.25
    clusters = cluster_packets([a, b])
    assert len(clusters) == 2


def test_fallback_hashtag_soup_never_merges():
    # Near-identical hashtag-only text: transcript_overlap is 0.667 on
    # tags alone, but content tokens are empty, so neither fallback rule
    # may fire — even from the same creator on the same day.
    a = pkt(
        "s1",
        "#northclip #riverland #celebritynews #dramawatch #trending",
        [],
        platform="youtube",
        handle="CreatorAlpha",
    )
    b = pkt(
        "s2",
        "#northclip #riverland #celebritynews #dramawatch #pakistan",
        [],
        platform="youtube",
        handle="CreatorAlpha",
    )
    assert content_tokens(a.text) == set()
    assert transcript_overlap(a.text, b.text) > 0.25
    clusters = cluster_packets([a, b])
    assert len(clusters) == 2


def test_same_creator_rule_merges_clip_and_post_same_day():
    # One shared distinctive token ("sunset"), overall overlap too low
    # and too few shared tokens for rule (a) — only the same-creator
    # rule merges this TikTok clip + Instagram post of the same drop.
    # TikTok carries published, Instagram carries posted_at.
    a = pkt(
        "c1",
        "Sunset  #creatoralpha",
        [],
        platform="tiktok",
        handle="@CreatorAlpha",
        metrics={"published": "2026-05-13T06:59:41+00:00"},
    )
    b = pkt(
        "c2",
        "Sunset   @fourpakistan_",
        [],
        platform="instagram",
        handle="@CreatorAlpha",
        metrics={"posted_at": "2026-05-13T06:58:55+00:00"},
    )
    clusters = cluster_packets([a, b])
    assert len(clusters) == 1
    assert set(clusters[0].packet_ids) == {"c1", "c2"}


def test_same_creator_rule_needs_same_day():
    a = pkt(
        "c1",
        "Sunset  #creatoralpha",
        [],
        platform="tiktok",
        handle="@CreatorAlpha",
        metrics={"published": "2026-05-13T06:59:41+00:00"},
    )
    b = pkt(
        "c2",
        "Sunset   @fourpakistan_",
        [],
        platform="instagram",
        handle="@CreatorAlpha",
        metrics={"posted_at": "2026-05-20T06:58:55+00:00"},
    )
    clusters = cluster_packets([a, b])
    assert len(clusters) == 2


def test_same_creator_rule_excludes_news_outlets():
    # Same outlet, same published day, shared generic tokens ("youtuber",
    # "court") — but two different stories. An outlet is not a creator:
    # the same-creator rule must not fire for news feeds.
    a = pkt(
        "d1",
        "YouTuber CreatorAlpha assaulted by lawyers at City Court",
        [],
        platform="news",
        handle="Daily Chronicle",
        metrics={"published": "Tue, 30 Dec 2025 08:00:00 GMT"},
    )
    b = pkt(
        "d2",
        "Court hands double life sentences to YouTuber CreatorBeta for waging war",
        [],
        platform="news",
        handle="Daily Chronicle",
        metrics={"published": "Tue, 30 Dec 2025 08:00:00 GMT"},
    )
    clusters = cluster_packets([a, b])
    assert len(clusters) == 2


def test_fallback_only_for_unknown_creators_when_graph_known():
    # Entity-graph wiring (2026-12-06): with known_creators given, the
    # text fallback fires only when BOTH packets are entity-less AND
    # neither creator is in the graph.
    a = pkt("u1", "some random text with no entities", [],
            handle="BrandNewCreator")
    b = pkt("u2", "some random text with no entities", [],
            handle="BrandNewCreator")
    # Both unknown: fallback merges.
    assert len(cluster_packets([a, b], known_creators={"someoneelse"})) == 1
    # Both known: fallback must not fire — two singletons.
    assert len(cluster_packets(
        [a, b], known_creators={"brandnewcreator"})) == 2
    # One known, one unknown: still no fallback merge.
    c = pkt("u3", "some random text with no entities", [],
            handle="OtherNewCreator")
    assert len(cluster_packets(
        [a, c], known_creators={"brandnewcreator"})) == 2
    # No graph (known_creators=None): previous behaviour — merges.
    assert len(cluster_packets([a, b])) == 1


def test_fallback_never_rescues_below_threshold_entity_overlap():
    # Two packets sharing exactly 1 entity with identical text: the
    # entity rule needs 2, and the fallback must NOT rescue them just
    # because their text overlaps — they carry entities, so they are
    # not brand-new unknown creators.
    a = pkt("e1", "some random text with no entities", ["SharedOne"])
    b = pkt("e2", "some random text with no entities", ["SharedOne"],
            handle="CreatorBeta")
    assert len(cluster_packets([a, b], min_shared_entities=2,
                               known_creators=set())) == 2


def test_fallback_eligible_when_only_entity_is_own_handle():
    # A new creator's packets always carry their own handle as an
    # entity (s03 enrich emits it) — that alone must NOT disqualify
    # them from the fallback: it is identity, not a story signal, and
    # one shared handle can never satisfy min_shared_entities=2.
    a = pkt("h1", "some random text with no entities", ["BrandNewCreator"],
            handle="BrandNewCreator")
    b = pkt("h2", "some random text with no entities", ["BrandNewCreator"],
            handle="BrandNewCreator")
    assert len(cluster_packets([a, b], min_shared_entities=2,
                               known_creators={"someoneelse"})) == 1
    assert len(cluster_packets([a, b], min_shared_entities=2,
                               known_creators={"brandnewcreator"})) == 2


def test_parse_ts_handles_rfc2822_and_iso():
    from datetime import datetime, timezone

    assert _parse_ts("Thu, 03 Dec 2026 06:41:12 GMT") == datetime(
        2026, 12, 3, 6, 41, 12, tzinfo=timezone.utc
    )
    assert _parse_ts("2026-12-03T06:41:12+00:00") == datetime(
        2026, 12, 3, 6, 41, 12, tzinfo=timezone.utc
    )
    assert _parse_ts("not a date") is None
    assert _parse_ts("") is None


def test_effective_date_prefers_published_then_posted_at():
    p = pkt("e1", "text", [], metrics={"published": "2026-05-13T06:59:41+00:00"})
    assert _effective_date(p).date().isoformat() == "2026-05-13"
    p2 = pkt("e2", "text", [], metrics={"posted_at": "2026-05-14T06:58:55+00:00"})
    assert _effective_date(p2).date().isoformat() == "2026-05-14"
    p3 = pkt("e3", "text", [], at="2026-12-01T10:00:00+00:00")
    assert _effective_date(p3).date().isoformat() == "2026-12-01"
