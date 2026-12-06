"""Tests: Pillar 5 wiring — the learning stage fed from the recorded
store (tasks 95, 96, 97, 94+98). Fixture-shaped store rows only,
no network: the stage must build races, mine Khabri comments, produce
peer items and apply recorded performance from packets.jsonl alone.
"""

import os

import pytest

from mittified_monitor.core.store import JsonlStore
from s10_learning.learning import Weights, run_learning_stage

KHABRI_FEED = ("https://www.youtube.com/feeds/videos.xml"
               "?channel_id=UCud90kujwIuVfxWUhzegBrQ")


def _seed_store(base: str) -> None:
    """Store rows shaped like the real collectors' output."""
    JsonlStore("leads", base=base).append({
        "lead_id": "L1", "title": "fixture lead",
        "entities": ["Fixture Alpha"], "platforms": ["youtube"],
        "temperature": "outrage", "score": 10.0, "status": "new",
        "created_at": "2026-12-06T00:00:00+00:00",
    })
    JsonlStore("decisions", base=base).append({
        "decision_id": "d1", "lead_id": "L1", "action": "cover",
        "decided_at": "2026-12-06T01:00:00+00:00", "actor": "zubair",
    })
    packets = JsonlStore("packets", base=base)
    # Mittified's own short (June) + Khabri's later cover (Dec) of the
    # same Rajab story -> a race Mittified wins.
    packets.append({
        "packet_id": "rss-mitti1",
        "source_url": "https://www.youtube.com/watch?v=MITTI00001",
        "captured_at": "2026-06-11T09:00:00+00:00",
        "creator_handle": "Mitti Fied", "platform": "youtube",
        "kind": "clip", "text": "#mittified #news #rajabbutt",
        "metrics": {"published": "2026-06-11T08:02:29+00:00",
                    "feed_url": "https://www.youtube.com/feeds/videos.xml"
                    "?channel_id=UCR0Myphu-wGUk68UaJgQ71g"},
    })
    packets.append({
        "packet_id": "rss-khabri1",
        "source_url": "https://www.youtube.com/watch?v=KHABRI0001",
        "captured_at": "2026-12-01T11:00:00+00:00",
        "creator_handle": "KHABRI 2.0", "platform": "youtube",
        "kind": "clip", "text": "Rajab Butt ANGRY REPLY To This Actress!!",
        "metrics": {"published": "2026-12-01T10:00:00+00:00",
                    "feed_url": KHABRI_FEED},
    })
    # Two recorded comments on the Khabri video; one asks for the song.
    for i, text in enumerate(["song name?", "great video, loved it"]):
        packets.append({
            "packet_id": f"yt-comment-{i}",
            "source_url": "https://www.youtube.com/watch?v=KHABRI0001"
                          f"#comment-{i}",
            "captured_at": "2026-12-02T06:00:00+00:00",
            "creator_handle": f"@viewer{i}", "platform": "youtube",
            "kind": "comment", "text": text,
            "metrics": {"published": "2026-12-01T12:00:00+00:00",
                        "video_id": "KHABRI0001", "comment_id": f"c{i}",
                        "like_count": 3},
        })
    # A peer story we never covered (Ducky), for the miss-audit.
    packets.append({
        "packet_id": "tt-ducky1",
        "source_url": "https://www.tiktok.com/@duckybhai/video/123",
        "captured_at": "2026-12-05T06:00:00+00:00",
        "creator_handle": "@duckybhai", "platform": "tiktok",
        "kind": "clip", "text": "Ducky Bhai reacts to the GTA video",
        "metrics": {"published": "2026-12-05T05:00:00+00:00"},
    })


def test_learning_stage_wires_races_comments_and_peers(tmp_path):
    base = str(tmp_path)
    _seed_store(base)
    result = run_learning_stage(base=base)

    # Task 93 (via the stage ledger): the cover was applied once.
    assert result["decisions_applied"] == 1
    # Task 96: 2 recorded Khabri comments read, 1 orphaned demand hit.
    assert result["orphaned_comments_checked"] == 2
    assert result["orphaned_demand_found"] == 1
    assert result["orphaned_demand_recorded"] == 1
    demand = JsonlStore("orphaned_demand", base=base).read_all()
    assert len(demand) == 1 and demand[0]["phrase"] == "song name"
    assert demand[0]["video_id"] == "KHABRI0001"
    # Task 97: peer items produced from the store, audit finds a miss.
    assert result["miss_audit"]["peer_items_built"] == 2  # Khabri + Ducky
    assert result["miss_audit"]["checked_peers"] == 2
    assert result["miss_audit"]["missed_items"] == 2
    # Missed creators = distinct new title-entities across both items:
    # rajab, butt, angry, reply, actress (Khabri) + ducky, bhai, reacts.
    assert result["miss_audit"]["missed_creators"] == 8
    # Task 95: one race built from real store timestamps, a win, and
    # the first surface (youtube) promoted on top of the cover lift:
    # platform:youtube 1.0 -> 1.10 (cover) -> 1.21 (race win).
    assert result["races_built"] == 1
    assert result["races_won"] == 1 and result["races_lost"] == 0
    assert result["races_promoted"] == 1
    races = JsonlStore("races", base=base).read_all()
    assert len(races) == 1 and races[0]["win_loss"] == "win"
    assert races[0]["lead_minutes"] > 1000
    assert Weights(path=os.path.join(base, "weights.json")).get(
        "platform:youtube") == pytest.approx(1.21)

    # Re-run: everything deduped — no double-counting anywhere.
    second = run_learning_stage(base=base)
    assert second["decisions_applied"] == 0
    assert second["orphaned_demand_recorded"] == 0
    assert second["miss_audit"]["peer_items_recorded"] == 0
    assert second["races_recorded"] == 0
    assert len(JsonlStore("orphaned_demand", base=base).read_all()) == 1
    assert len(JsonlStore("races", base=base).read_all()) == 1
    assert Weights(path=os.path.join(base, "weights.json")).get(
        "platform:youtube") == pytest.approx(1.21)


def test_learning_stage_applies_recorded_performance_and_recalibrates(tmp_path):
    """Tasks 94+98 via the learning stage: a recorded flop is applied
    (no fetch in this step) and the threshold moves on 5 recorded hits."""
    base = str(tmp_path)
    _seed_store(base)
    store = JsonlStore("performance", base=base)
    for i in range(5):
        store.append({
            "video_id": f"hit{i}", "lead_id": f"L{i}",
            "creator_handle": "fixture-alpha", "platform": "youtube",
            "views_7d": 24000, "baseline_median_views": 10000.0,
            "verdict": "hit", "applied": True,
            "recorded_at": "2026-12-05T00:00:00+00:00",
        })
    store.append({
        "video_id": "flop1", "lead_id": "L1",
        "creator_handle": "fixture-alpha", "platform": "youtube",
        "views_7d": 2000, "baseline_median_views": 10000.0,
        "verdict": "flop", "applied": False,
        "recorded_at": "2026-12-05T00:00:00+00:00",
    })
    result = run_learning_stage(base=base)
    perf = result["performance"]
    assert perf["applied"] == 1 and perf["flops"] == 1
    assert perf["recalibration"]["changed"] is True
    assert perf["recalibration"]["threshold"] == pytest.approx(2.16)
    # The flop dropped the creator weight (cover had lifted youtube).
    assert Weights(path=os.path.join(base, "weights.json")).get(
        "creator:fixture-alpha") == pytest.approx(0.85)
