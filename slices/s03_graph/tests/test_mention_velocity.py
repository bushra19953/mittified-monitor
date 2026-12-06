"""Tests for mention_velocity.py — SOP tasks 25–27, deep layer.

Fixtures only, no network, no real handles. The dates are fictional
backfill dates; the one real-world-shaped case is the RFC-822 "GMT"
regression (a bare ``"T" in value`` test misroutes every GMT date).
"""

from datetime import datetime, timedelta, timezone

from mittified_monitor.core.models import AssetPacket
from s03_graph.mention_velocity import (
    mention_series,
    packet_mentioned_entities,
    parse_published,
    rank_velocity,
    velocity_for_entity,
)


def _packet(packet_id, text, handle, platform="news", published=""):
    return AssetPacket(
        packet_id=packet_id,
        source_url=f"https://example.invalid/{packet_id}",
        captured_at="2026-12-06T01:31:25+00:00",
        creator_handle=handle,
        platform=platform,
        kind="post",
        text=text,
        metrics={"published": published} if published else {},
    )


def _dt(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


# --- parse_published ---------------------------------------------------------

def test_parse_published_iso():
    p = _packet("a", "x", "H", published="2026-06-11T11:26:36+00:00")
    assert parse_published(p) == _dt("2026-06-11T11:26:36+00:00")


def test_parse_published_rfc822_gmt_not_misrouted():
    # Regression: "GMT" contains a T, so a naive `"T" in value` check
    # sends RFC-822 dates down the ISO branch and returns None.
    p = _packet("a", "x", "H", published="Mon, 09 Feb 2026 08:00:00 GMT")
    assert parse_published(p) == _dt("2026-02-09T08:00:00+00:00")


def test_parse_published_rfc822_offset():
    p = _packet("a", "x", "H", published="Wed, 31 Jul 2024 00:00:00 +0400")
    assert parse_published(p) == _dt("2024-07-30T20:00:00+00:00")


def test_parse_published_missing_or_garbage_is_none():
    assert parse_published(_packet("a", "x", "H")) is None
    assert parse_published(_packet("a", "x", "H", published="soon")) is None
    assert parse_published(_packet("a", "x", "H", published="")) is None


# --- entity matching -----------------------------------------------------------

def test_mentioned_entities_excludes_own_handle_and_generic():
    roster = ["Ducky Bhai", "Rajab Butt", "YouTube", "Wife"]
    p = _packet(
        "a",
        "YouTube reacts as Ducky Bhai meets Rajab Butt; his wife watches",
        "Ducky Bhai",
    )
    found = packet_mentioned_entities(p, roster)
    assert found == {"Rajab Butt"}  # own handle out, YouTube/Wife out


def test_word_boundaries_stop_substring_false_positives():
    # Regression (live data): the 2-letter roster node "AI" matched the
    # substring "ai" inside "said" / "against" / "available" in 152 of
    # 413 packets and produced 9 fake correlated stories. Word-boundary
    # matching must not fire on "said", and "Naz" must not fire on
    # "nazrana" — while a real standalone token still matches.
    roster = ["AI", "Naz", "Ducky Bhai"]
    p = _packet(
        "a",
        "He said the nazrana was against the rules, available online",
        "Desk",
    )
    assert packet_mentioned_entities(p, roster) == set()
    p2 = _packet("b", "Ducky Bhai posted a new video", "Desk")
    assert packet_mentioned_entities(p2, roster) == {"Ducky Bhai"}
    p3 = _packet("c", "Naz and Jihan host the show", "Desk")
    assert packet_mentioned_entities(p3, roster) == {"Naz"}


def test_mentioned_entities_empty_roster_is_empty():
    p = _packet("a", "Ducky Bhai does a thing", "Someone")
    assert packet_mentioned_entities(p, []) == set()


# --- velocity ------------------------------------------------------------------

def _times(days_ago_counts, now):
    """Build a mention list: {days_ago: count} -> datetimes before now."""
    out = []
    for days_ago, count in days_ago_counts.items():
        for i in range(count):
            out.append(now - timedelta(days=days_ago, hours=i))
    return out


def test_small_creator_spiking_beats_big_creator_flat():
    # Task 25 shape, on mentions: small creator jumps from a 1/day
    # active-day baseline to 21 mentions in 7d (3/day); big creator flat
    # at 10/day the whole time.
    now = _dt("2026-12-05T12:00:00+00:00")
    small = _times({90: 1, 80: 1, 70: 1, 60: 1, 50: 1, 6: 3, 5: 3, 4: 3,
                    3: 3, 2: 3, 1: 3, 0: 3}, now)
    big = []
    for d in range(1, 91):
        big.extend(_times({d: 10}, now))
    small_v = velocity_for_entity(small, "Small", now)
    big_v = velocity_for_entity(big, "Big", now)
    assert small_v.verdict == "spiking"
    assert small_v.velocity_ratio is not None and small_v.velocity_ratio >= 2.0
    assert big_v.verdict == "flat"
    # Flat means a ratio near 1 (the 7d window is inclusive at both ends,
    # so the exact count depends on boundary hours — the band is the
    # property that matters, not the third decimal).
    assert big_v.velocity_ratio is not None and 0.8 < big_v.velocity_ratio < 1.2
    assert small_v.velocity_ratio > big_v.velocity_ratio


def test_no_baseline_never_reports_a_ratio():
    now = _dt("2026-12-05T12:00:00+00:00")
    first = _times({2: 3, 1: 2}, now)  # never seen in the 90d baseline
    v = velocity_for_entity(first, "Newcomer", now)
    assert v.verdict == "no_baseline"
    assert v.velocity_ratio is None
    assert v.robust_z is None


def test_silent_when_nothing_recent():
    now = _dt("2026-12-05T12:00:00+00:00")
    old = _times({80: 2, 70: 2}, now)
    v = velocity_for_entity(old, "Gone Quiet", now)
    assert v.verdict == "silent"
    assert v.count_7d == 0


def test_rank_velocity_orders_spiking_first():
    now = _dt("2026-12-05T12:00:00+00:00")
    series = {
        "Flat Big": [now - timedelta(days=d)
                     for d in range(1, 91) for _ in range(5)],
        "Spiking Small": _times({90: 1, 80: 1, 70: 1, 6: 3, 5: 3, 4: 3, 3: 3,
                                 2: 3, 1: 3, 0: 3}, now),
        "Newcomer": _times({1: 2}, now),
        "Silent": _times({80: 1}, now),
    }
    ranked = rank_velocity(series, now)
    assert [r.entity for r in ranked] == [
        "Spiking Small", "Newcomer", "Flat Big", "Silent",
    ]
    assert ranked[0].verdict == "spiking"
    assert ranked[1].verdict == "no_baseline"


def test_mention_series_counts_undated_packets():
    roster = ["Ducky Bhai"]
    packets = [
        _packet("a", "Ducky Bhai news", "Desk", published="Mon, 01 Dec 2026 08:00:00 GMT"),
        _packet("b", "Ducky Bhai again", "Desk", published="Tue, 02 Dec 2026 08:00:00 GMT"),
        _packet("c", "Ducky Bhai undated", "Desk"),
    ]
    series, coverage = mention_series(packets, roster)
    assert coverage == {
        "packets": 3, "dated_packets": 2, "undated_packets": 1,
        "entities_seen": 1,
    }
    assert len(series["Ducky Bhai"]) == 2
    assert series["Ducky Bhai"][0] < series["Ducky Bhai"][1]
