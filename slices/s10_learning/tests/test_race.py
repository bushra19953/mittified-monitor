"""Tests: task 95 lead_minutes / win-loss. Fixture timestamps only."""

import pytest

from s10_learning.learning import Weights
from s10_learning.race import (
    RaceRecord,
    is_breakout,
    lead_minutes,
    promote_first_surface,
    win_loss,
)


def _rec(comp_ts="2026-12-01T12:00:00+00:00", ours_ts="2026-12-01T10:00:00+00:00",
         comp_views=None, ours_views=None, first_surface="youtube"):
    return RaceRecord(story_id="S1", competitor="Khabri 2.0",
                      competitor_upload_ts=comp_ts, mittified_upload_ts=ours_ts,
                      competitor_views=comp_views, mittified_views=ours_views,
                      first_surface=first_surface)


def test_lead_minutes_positive_when_we_are_first():
    assert lead_minutes(_rec()) == pytest.approx(120.0)


def test_lead_minutes_negative_when_competitor_first():
    rec = _rec(comp_ts="2026-12-01T09:00:00+00:00")
    assert lead_minutes(rec) == pytest.approx(-60.0)


def test_lead_minutes_none_when_unpublished():
    assert lead_minutes(_rec(ours_ts="")) is None
    assert lead_minutes(_rec(comp_ts="")) is None


def test_win_loss_states():
    assert win_loss(_rec()) == "win"
    assert win_loss(_rec(comp_ts="2026-12-01T09:00:00+00:00")) == "loss"
    assert win_loss(_rec(comp_ts="")) == "uncontested"
    assert win_loss(_rec(ours_ts="")) == "pending"


def test_breakout_at_1_5x():
    rec = _rec(ours_views=90000)
    assert is_breakout(rec, 60000) is True
    assert is_breakout(rec, 60001) is False
    assert is_breakout(_rec(ours_views=None), 60000) is False
    assert is_breakout(_rec(ours_views=90000), 0) is False


def test_promote_first_surface_only_on_win(tmp_path):
    w = Weights(path=str(tmp_path / "w.json"))
    changes = promote_first_surface(w, _rec())
    assert changes["platform:youtube"][1] == pytest.approx(1.10)
    assert promote_first_surface(w, _rec(comp_ts="2026-12-01T09:00:00+00:00")) == {}


def test_promote_needs_first_surface(tmp_path):
    w = Weights(path=str(tmp_path / "w.json"))
    assert promote_first_surface(w, _rec(first_surface="")) == {}


# --- Task 95 producer: RaceRecords built from recorded packets --------

from s10_learning.race import build_race_records


def _clip(handle, text, published, platform="youtube", video_id="VID123456"):
    return {
        "packet_id": f"pkt-{video_id}",
        "source_url": f"https://www.youtube.com/watch?v={video_id}",
        "captured_at": "2026-12-06T06:00:00+00:00",
        "creator_handle": handle, "platform": platform, "kind": "clip",
        "text": text,
        "metrics": {"published": published},
    }


def test_build_race_records_win_from_store_packets():
    """Mittified covered Rajab in June; Khabri covered him in December
    — same story token, our upload first: a win with positive
    lead_minutes, from recorded timestamps only."""
    packets = [
        _clip("Mitti Fied", "#mittified #news #rajabbutt",
              "2026-06-11T08:02:29+00:00", video_id="MITTI00001"),
        _clip("KHABRI 2.0", "Rajab Butt ANGRY REPLY To This Actress!!",
              "2026-12-01T10:00:00+00:00", video_id="KHABRI0001"),
    ]
    recs = build_race_records(packets)
    assert len(recs) == 1
    rec = recs[0]
    assert rec.competitor == "Khabri 2.0"
    assert win_loss(rec) == "win"
    # 2026-06-11T08:02:29 -> 2026-12-01T10:00:00 = 173d 1h57m31s.
    assert lead_minutes(rec) == pytest.approx(249237.5, abs=1.0)
    assert rec.first_surface == "youtube"


def test_build_race_records_loss_when_competitor_first():
    packets = [
        _clip("Mitti Fied", "#mittified #news #rajabbutt",
              "2026-12-05T08:00:00+00:00", video_id="MITTI00001"),
        _clip("KHABRI 2.0", "Rajab Butt ANGRY REPLY To This Actress!!",
              "2026-12-01T10:00:00+00:00", video_id="KHABRI0001"),
    ]
    recs = build_race_records(packets)
    assert len(recs) == 1
    assert win_loss(recs[0]) == "loss"
    assert lead_minutes(recs[0]) < 0


def test_build_race_records_needs_shared_topic():
    packets = [
        _clip("Mitti Fied", "#mittified #news #cricket",
              "2026-06-11T08:00:00+00:00", video_id="MITTI00001"),
        _clip("KHABRI 2.0", "Rajab Butt ANGRY REPLY",
              "2026-12-01T10:00:00+00:00", video_id="KHABRI0001"),
    ]
    assert build_race_records(packets) == []


def test_build_race_records_rejects_single_first_name_match():
    """One shared first name is not a story: 'Momin Iqbal' (Mittified
    hashtag) vs 'Momin Saqib' (Khabri title) must not mint a race."""
    packets = [
        _clip("Mitti Fied", "#mittified #news #mominaiqbal",
              "2026-06-08T11:00:00+00:00", video_id="MITTI00001"),
        _clip("KHABRI 2.0", "Big Drama Company EXPOSED Raza Samo | "
              "Momin Saqib ANGRY!",
              "2026-11-28T16:00:00+00:00", video_id="KHABRI0001"),
    ]
    assert build_race_records(packets) == []


def test_build_race_records_rejects_year_only_match():
    """A shared year (2026) is not a story topic."""
    packets = [
        _clip("Mitti Fied", "June 8, 2026",
              "2026-06-08T05:00:00+00:00", video_id="MITTI00001"),
        _clip("KHABRI 2.0", "4Thrives Ready For Pmgc 2026",
              "2026-12-01T10:00:00+00:00", video_id="KHABRI0001"),
    ]
    assert build_race_records(packets) == []


def test_build_race_records_soomro_from_posted_at():
    """Soomro Says posts carry posted_at (Instagram), not published —
    the race still builds from the recorded timestamp."""
    ours = _clip("Mitti Fied", "#mittified #news #rajabbutt",
                 "2026-06-11T08:00:00+00:00", video_id="MITTI00001")
    soomro = {
        "packet_id": "pkt-soomro1",
        "source_url": "https://www.instagram.com/p/ABC123/",
        "captured_at": "2026-12-06T06:00:00+00:00",
        "creator_handle": "@soomrosays", "platform": "instagram",
        "kind": "post", "text": "Rajab Butt breaks silence",
        "metrics": {"posted_at": "2026-12-03T09:00:00+00:00"},
    }
    recs = build_race_records([ours, soomro])
    assert len(recs) == 1
    assert recs[0].competitor == "Soomro Says"
    assert win_loss(recs[0]) == "win"
