"""Tests for creator histories — phase-2 deep / early-trend work.

Fixtures only: all handles are fictional (fixture_*). No network, no real
handles, no view data anywhere — the tests also pin the honest limit that
RSS packets carry no view counts (velocity_available is always False).
"""

from datetime import datetime, timedelta, timezone

import pytest
from fixtures import NOW, node, ts
from mittified_monitor.core.store import JsonlStore
from recruitment.histories import (
    build_creator_histories,
    build_history_run,
    creator_kind,
    detect_rising,
    parse_published,
    robust_z,
    update_probation_state,
)
from recruitment.models import CreatorHistory
from recruitment.pipeline import RecruitmentEngine, run_histories_stage


def pkt(handle, platform="youtube", days_ago=0.0, text="", captured_days_ago=0.0):
    return {
        "packet_id": f"pkt-{handle}-{days_ago}",
        "source_url": "https://example.invalid/item",
        "captured_at": ts(captured_days_ago),
        "creator_handle": handle,
        "platform": platform,
        "kind": "post",
        "text": text,
        "metrics": {"published": ts(days_ago)},
        "raw_path": "",
        "blocked_reason": "",
    }


def steady_packets(handle, count=11, gap_days=3.0, end_days_ago=0.0):
    """One packet every `gap_days` days, most recent `end_days_ago` ago."""
    return [
        pkt(handle, days_ago=end_days_ago + gap_days * i,
            text=f"#{handle} update {i}")
        for i in range(count)
    ]


def bursty_packets(handle):
    """One packet a week for 8 weeks (most recent 14 days ago), then 6
    packets in the last week."""
    out = [pkt(handle, days_ago=7.0 * i) for i in range(2, 10)]
    out += [pkt(handle, days_ago=float(d)) for d in (6, 5, 4, 3, 2, 1)]
    return out


# --- timestamp parsing --------------------------------------------------------
def test_parse_published_iso_and_rfc822_and_garbage():
    assert parse_published("2026-12-06T01:31:25+00:00") == datetime(
        2026, 12, 6, 1, 31, 25, tzinfo=timezone.utc)
    assert parse_published("Wed, 31 Jul 2024 00:00:00 +0400") == datetime(
        2024, 7, 30, 20, 0, 0, tzinfo=timezone.utc)
    assert parse_published("2026-12-06T01:31:25Z") == datetime(
        2026, 12, 6, 1, 31, 25, tzinfo=timezone.utc)
    assert parse_published("not a date") is None
    assert parse_published("") is None
    assert parse_published(None) is None


def test_robust_z_uses_mad_floor():
    assert robust_z(6.0, 1.0, 0.0) == 5.0  # MAD 0 -> floor 1, never div/0
    assert robust_z(1.0, 1.0, 0.0) == 0.0


# --- creator kind -------------------------------------------------------------
def test_creator_kind_outlet_and_artifact_never_creator():
    assert creator_kind("youtube", "Fixture Creator") == "creator"
    assert creator_kind("podcasts", "Fixture Show") == "creator"
    assert creator_kind("news", "Fixture Daily") == "outlet"
    assert creator_kind("news", "none@none.com (Reuters)") == "artifact"
    assert creator_kind("youtube", "none@none.com (AFP)") == "artifact"
    assert creator_kind("news", "https://example.invalid/") == "artifact"
    assert creator_kind("news", "| Associated Press") == "artifact"
    assert creator_kind("youtube", "") == "artifact"


# --- baselines ----------------------------------------------------------------
def test_steady_creator_gets_median_mad_baseline():
    histories, _ = build_creator_histories(steady_packets("fixture_steady"),
                                            now=NOW)
    assert len(histories) == 1
    h = histories[0]
    assert h.baseline_status == "baselined"
    assert h.packet_count == 11
    assert h.dated_count == 11
    assert h.median_gap_days == 3.0
    assert h.mad_gap_days == 0.0
    assert h.median_weekly_posts > 0
    assert h.velocity_available is False
    assert h.velocity_reason == "no_view_data_in_feed"
    assert h.burst is False
    assert h.top_hashtags[0][0] == "fixture_steady"


def test_thin_baseline_for_one_packet_creator():
    histories, _ = build_creator_histories([pkt("fixture_thin")], now=NOW)
    h = histories[0]
    assert h.baseline_status == "thin"
    assert "only 1 packet" in h.baseline_reason
    assert h.median_gap_days is None
    assert h.span_days == 0.0
    assert h.packet_count == 1


def test_four_packets_still_thin():
    histories, _ = build_creator_histories(
        steady_packets("fixture_four", count=4), now=NOW)
    assert histories[0].baseline_status == "thin"


def test_unparseable_dates_counted_not_timed():
    bad = pkt("fixture_messy")
    bad["metrics"] = {"published": "not a date"}
    histories, _ = build_creator_histories(
        [bad] + steady_packets("fixture_messy", count=5), now=NOW)
    h = histories[0]
    assert h.packet_count == 6
    assert h.dated_count == 5
    assert h.unparseable_dates == 1
    assert h.baseline_status == "baselined"


def test_cross_platform_alias_merges_into_one_history():
    nodes = [node("fixture_alpha", "Fixture Alpha",
                  aliases={"youtube": "alpha_yt", "x": "alpha_x"})]
    packets = [
        pkt("alpha_yt", platform="youtube", days_ago=1),
        pkt("alpha_x", platform="x", days_ago=2),
        pkt("alpha_yt", platform="youtube", days_ago=3),
    ]
    histories, _ = build_creator_histories(packets, nodes=nodes, now=NOW)
    assert len(histories) == 1
    assert histories[0].creator_key == "fixture_alpha"
    assert histories[0].packet_count == 3
    assert histories[0].platforms == ["x", "youtube"]


# --- bursts and rising --------------------------------------------------------
def test_burst_against_own_baseline():
    histories, _ = build_creator_histories(bursty_packets("fixture_bursty"),
                                            now=NOW)
    h = histories[0]
    assert h.burst is True
    assert h.own_baseline_z >= 2.0
    assert h.recent_count == 6
    assert h.median_weekly_posts == 1.0


def test_unseen_creator_spiking_vs_roster_is_rising():
    packets = []
    for i in range(4):
        packets += steady_packets(f"fixture_steady_{i}", count=6)
    packets += bursty_packets("fixture_riser")
    histories, _ = build_creator_histories(packets, now=NOW)
    rising = detect_rising(histories, known_keys=set(), now=NOW)
    assert [c.handle for c in rising] == ["fixture_riser"]
    cand = rising[0]
    assert cand.source == "history_burst"
    assert cand.role == "riser"
    assert cand.state == "probation"
    assert cand.velocity >= 2.0


def test_known_creator_burst_is_flagged_not_recruited():
    packets = bursty_packets("fixture_known")
    nodes = [node("fixture_known", "Fixture Known")]
    histories, _ = build_creator_histories(packets, nodes=nodes, now=NOW)
    assert histories[0].burst is True
    assert histories[0].burst_count == 1
    assert histories[0].probation_state == "none"  # known: no probation
    rising = detect_rising(histories, known_keys={"fixture_known"}, now=NOW)
    assert rising == []


def test_probation_refused_for_known_creator_but_burst_counted():
    state = update_probation_state(
        None, burst=True, below_median=False, now=NOW, allow_probation=False)
    assert state["probation_state"] == "none"
    assert state["burst_count"] == 1
    assert state["burst_times"] == [NOW.isoformat(timespec="seconds")]


def test_outlet_and_artifact_bursts_never_recruited():
    packets = [pkt("Fixture Daily", platform="news", days_ago=float(d))
               for d in range(10)]
    packets += [pkt("none@none.com (Reuters)", platform="news", days_ago=float(d))
                for d in range(10)]
    histories, _ = build_creator_histories(packets, now=NOW)
    assert {h.creator_kind for h in histories} == {"outlet", "artifact"}
    assert detect_rising(histories, known_keys=set(), now=NOW) == []


# --- probation state machine --------------------------------------------------
def _prev(**overrides):
    base = CreatorHistory(creator_key="k", display_handle="Fixture X")
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


def test_probation_first_burst_places_second_graduates():
    first = update_probation_state(None, burst=True, below_median=False, now=NOW)
    assert first["probation_state"] == "probation"
    assert first["burst_count"] == 1
    prev = _prev(**first)
    later = NOW + timedelta(hours=25)
    second = update_probation_state(prev, burst=True, below_median=False, now=later)
    assert second["probation_state"] == "graduated"
    assert second["burst_count"] == 2


def test_same_window_repeat_burst_is_not_independent():
    first = update_probation_state(None, burst=True, below_median=False, now=NOW)
    prev = _prev(**first)
    again = update_probation_state(
        prev, burst=True, below_median=False, now=NOW + timedelta(hours=2))
    assert again["probation_state"] == "probation"
    assert again["burst_count"] == 1


def test_five_below_median_runs_demotes_probation():
    state = update_probation_state(None, burst=True, below_median=False, now=NOW)
    prev = _prev(**state)
    for _ in range(4):
        state = update_probation_state(
            prev, burst=False, below_median=True, now=NOW)
        prev = _prev(**state)
        assert prev.probation_state == "probation"
    state = update_probation_state(prev, burst=False, below_median=True, now=NOW)
    assert state["probation_state"] == "demoted"
    assert state["below_median_streak"] == 5


def test_probation_expires_after_14_days():
    state = update_probation_state(None, burst=True, below_median=False, now=NOW)
    prev = _prev(**state)
    expired = update_probation_state(
        prev, burst=False, below_median=False, now=NOW + timedelta(days=15))
    assert expired["probation_state"] == "expired"


# --- full run -----------------------------------------------------------------
def test_history_run_single_capture_day_turnover_not_assessable():
    packets = steady_packets("fixture_a", count=6)
    run = build_history_run(packets, now=NOW)
    assert run.capture_days == 1
    assert run.baselined_count == 1
    assert run.thin_count == 0
    assert any("not assessable" in note for note in run.notes)
    assert any("no_view_data_in_feed" in note.lower()
               or "View velocity unavailable" in note for note in run.notes)


def test_engine_build_histories_persists_and_carries_probation(tmp_path):
    engine = RecruitmentEngine(store_base=str(tmp_path))
    packets = bursty_packets("fixture_riser")
    # Quiet creators hold the roster median at 0 so the riser stands out.
    for i in range(3):
        packets += steady_packets(f"fixture_quiet_{i}", count=6,
                                  end_days_ago=30.0)
    run1 = engine.build_histories(packets, nodes=[], now=NOW)
    assert len(run1.rising) == 1
    assert run1.rising[0].state == "probation"
    assert len(engine.load_histories()) == 4  # riser + 3 quiet creators
    assert len(engine.load_rising_candidates()) == 1
    # Second run 25h later: same burst, now independent -> graduated.
    run2 = engine.build_histories(
        packets, nodes=[], now=NOW + timedelta(hours=25))
    hist = engine.load_histories()["youtube:fixture_riser"]
    assert hist.probation_state == "graduated"
    assert hist.burst_count == 2
    assert run2.rising == []  # graduated: no longer a fresh rising candidate


def test_run_histories_stage_writes_real_files(tmp_path):
    packets_dir = tmp_path / "packets_in"
    out_dir = tmp_path / "out"
    packets_dir.mkdir()
    store = JsonlStore("packets", base=str(packets_dir))
    for row in steady_packets("fixture_stage", count=6):
        store.append(row)
    for row in bursty_packets("fixture_stage_riser"):
        store.append(row)
    # Three quiet creators (last post 30 days ago) hold the roster
    # recent-count median at 0, so the riser's burst stands out.
    for i in range(3):
        for row in steady_packets(f"fixture_quiet_{i}", count=6,
                                  end_days_ago=30.0):
            store.append(row)
    graph = JsonlStore("graph_state", base=str(out_dir))
    graph.append({"type": "snapshot", "at": ts(0),
                  "nodes": [{"node_id": "fixture_stage",
                             "canonical_name": "Fixture Stage",
                             "aliases": {}, "subscribers": 0,
                             "baseline_median_views": 0.0, "state": "cold",
                             "last_seen_at": ts(0)}]})
    report = run_histories_stage(
        base=str(out_dir), packets_base=str(packets_dir), now=NOW)
    assert report["packets_read"] == 38
    assert report["creators"] == 5
    assert report["baselined"] == 5
    assert report["rising"] == 1
    assert report["rising_handles"] == ["fixture_stage_riser"]
    assert (out_dir / "creator_histories.jsonl").exists()
    assert (out_dir / "rising_candidates.jsonl").exists()
    rows = JsonlStore("creator_histories", base=str(out_dir)).read_all()
    assert {r["display_handle"] for r in rows} == {
        "fixture_stage", "fixture_stage_riser",
        "fixture_quiet_0", "fixture_quiet_1", "fixture_quiet_2"}
    # Packet source untouched: no history files written into it.
    assert not (packets_dir / "creator_histories.jsonl").exists()


def test_run_histories_stage_reads_roster_from_packet_source(tmp_path):
    """Regression: when packets and graph live in the source dir and
    outputs go elsewhere, the roster must still come from the source
    dir — otherwise every known creator looks "unseen" and is falsely
    recruited as rising."""
    packets_dir = tmp_path / "packets_in"
    out_dir = tmp_path / "out"
    packets_dir.mkdir()
    store = JsonlStore("packets", base=str(packets_dir))
    for row in bursty_packets("fixture_known_riser"):
        store.append(row)
    for i in range(3):
        for row in steady_packets(f"fixture_quiet_{i}", count=6,
                                  end_days_ago=30.0):
            store.append(row)
    # Graph snapshot lives in the SOURCE dir, not the output dir.
    graph = JsonlStore("graph_state", base=str(packets_dir))
    graph.append({"type": "snapshot", "at": ts(0),
                  "nodes": [{"node_id": "fixture_known_riser",
                             "canonical_name": "Fixture Known Riser",
                             "aliases": {}, "subscribers": 0,
                             "baseline_median_views": 0.0, "state": "cold",
                             "last_seen_at": ts(0)}]})
    report = run_histories_stage(
        base=str(out_dir), packets_base=str(packets_dir), now=NOW)
    assert report["rising"] == 0
    assert report["burst_handles"] == ["fixture_known_riser"]
    assert not (out_dir / "rising_candidates.jsonl").exists() or (
        JsonlStore("rising_candidates", base=str(out_dir)).read_all() == [])


# --- task 26: MAD decides the probation demotion ------------------------------

def test_severe_mad_flop_counts_double_toward_demotion():
    state = update_probation_state(None, burst=True, below_median=False, now=NOW)
    prev = _prev(**state)
    prev.below_median_streak = 3
    # z=-3.0: a severe MAD flop counts double -> streak 3+2=5 -> demoted.
    out = update_probation_state(prev, burst=False, below_median=True, now=NOW,
                                 below_median_z=-3.0)
    assert out["probation_state"] == "demoted"
    assert out["below_median_streak"] == 5


def test_mild_below_median_run_counts_single():
    state = update_probation_state(None, burst=True, below_median=False, now=NOW)
    prev = _prev(**state)
    prev.below_median_streak = 3
    # Same below-median run, but z=-1.0 (wide MAD): single step, still probation.
    out = update_probation_state(prev, burst=False, below_median=True, now=NOW,
                                 below_median_z=-1.0)
    assert out["probation_state"] == "probation"
    assert out["below_median_streak"] == 4


def test_mad_demotes_through_real_history_build():
    # 5 posts/week for 5 weeks, then 1 this week: weekly buckets
    # [5,5,5,5,5,1] -> median 5, MAD 0, own_z = -4.0 (severe MAD flop).
    packets = [pkt("fixture_x", days_ago=0.0)]
    for week in range(1, 6):
        for j in range(5):
            packets.append(
                pkt("fixture_x", days_ago=7.0 * week + 1.0 + 0.5 * j))
    prev = CreatorHistory(
        creator_key="youtube:fixture_x", display_handle="fixture_x",
        probation_state="probation", below_median_streak=3,
        probation_started_at=ts(1), probation_expires_at=ts(-13))
    histories, _ = build_creator_histories(
        packets, now=NOW, previous={"youtube:fixture_x": prev})
    assert len(histories) == 1
    assert histories[0].own_baseline_z == -4.0
    assert histories[0].probation_state == "demoted"
    assert histories[0].below_median_streak == 5


def test_wide_mad_history_build_stays_on_probation():
    # Weekly buckets [9,1,9,1,9,1] -> median 5, MAD 4, own_z = -1.0:
    # below median but NOT severe, so the streak moves by one only.
    packets = [pkt("fixture_x", days_ago=0.0)]
    counts = [9, 1, 9, 1, 9]
    for week, count in enumerate(counts, start=1):
        for j in range(count):
            packets.append(
                pkt("fixture_x", days_ago=7.0 * week + 1.0 + 0.5 * j))
    prev = CreatorHistory(
        creator_key="youtube:fixture_x", display_handle="fixture_x",
        probation_state="probation", below_median_streak=3,
        probation_started_at=ts(1), probation_expires_at=ts(-13))
    histories, _ = build_creator_histories(
        packets, now=NOW, previous={"youtube:fixture_x": prev})
    assert len(histories) == 1
    assert histories[0].own_baseline_z == -1.0
    assert histories[0].probation_state == "probation"
    assert histories[0].below_median_streak == 4
