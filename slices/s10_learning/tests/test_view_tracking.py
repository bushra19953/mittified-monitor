"""Tests: headless view tracking + objective-outcome learning (Blocker 1).

Fixtures only, no network — the fetch function is always a stub.
No tkinter anywhere in this module's import chain.
"""

import json
import os

import pytest

from mittified_monitor.core.store import JsonlStore
from s10_learning.learning import Weights, run_learning_stage
from s10_learning.view_tracking import (
    apply_objective_learning,
    build_watchlist,
    channel_baselines,
    detect_breakouts,
    latest_series,
    run_view_tracking_stage,
)

KHABRI = "Khabri 2.0"
SOOMRO = "Soomro Says"
MITTI = "Mitti Fied"


def _seed_packet(base, handle, video_id, published, url=None, kind="clip",
                 packet_id=None):
    JsonlStore("packets", base=base).append({
        "packet_id": packet_id or f"pkt-{video_id}",
        "source_url": url or f"https://www.youtube.com/watch?v={video_id}",
        "captured_at": "2026-12-06T06:00:00+00:00",
        "creator_handle": handle,
        "platform": "youtube",
        "kind": kind,
        "text": f"fixture video {video_id}",
        "metrics": {"published": published},
    })


def _seed_lead(base, lead_id="L1", entities=("Fixture Alpha",),
               platforms=("youtube",), temperature="outrage",
               receipt_url=""):
    JsonlStore("leads", base=base).append({
        "lead_id": lead_id, "title": "fixture lead",
        "entities": list(entities), "platforms": list(platforms),
        "earliest_receipt_at": "2026-12-06T00:00:00+00:00",
        "earliest_receipt_url": receipt_url,
        "temperature": temperature, "score": 10.0, "status": "new",
        "created_at": "2026-12-06T00:00:00+00:00",
    })


def _seed_cluster(base, cluster_id, lead_id, packet_ids):
    JsonlStore("clusters", base=base).append({
        "cluster_id": cluster_id, "lead_id": lead_id,
        "packet_ids": list(packet_ids),
    })


def _seed_series(base, video_id, handle, views, fetched_at):
    JsonlStore("view_series", base=base).append({
        "video_id": video_id, "creator_handle": handle,
        "platform": "youtube",
        "source_url": f"https://www.youtube.com/watch?v={video_id}",
        "views": views, "fetched_at": fetched_at,
        "age_hours": 100.0, "tls_verified": True,
    })


def _khabri_set(base):
    """6 Khabri videos: 5 ordinary (~100 views) + 1 breakout (1000)."""
    for i, vid in enumerate(["KBR10000001", "KBR10000002", "KBR10000003", "KBR10000004", "KBR10000005"]):
        _seed_packet(base, KHABRI, vid, f"2026-12-0{i + 1}T00:00:00+00:00")
    _seed_packet(base, KHABRI, "KBR1BREAK01", "2026-12-06T00:00:00+00:00")


def _soomro_set(base):
    for i, vid in enumerate(["SMR10000001", "SMR10000002", "SMR10000003", "SMR10000004", "SMR10000005", "SMR10000006"]):
        _seed_packet(base, SOOMRO, vid, f"2026-12-0{i + 1}T00:00:00+00:00")


def _series_for_baselines(base):
    for vid, views in [("KBR10000001", 100), ("KBR10000002", 120), ("KBR10000003", 110),
                       ("KBR10000004", 130), ("KBR10000005", 90), ("KBR1BREAK01", 1000)]:
        _seed_series(base, vid, KHABRI, views, "2026-12-06T12:00:00+00:00")
    for vid, views in [("SMR10000001", 200), ("SMR10000002", 210), ("SMR10000003", 190),
                       ("SMR10000004", 220), ("SMR10000005", 205), ("SMR10000006", 215)]:
        _seed_series(base, vid, SOOMRO, views, "2026-12-06T12:00:00+00:00")


def _stub_fetch(views_by_id, failures=()):
    def fetch(url):
        import re
        vid = re.search(r"v=([A-Za-z0-9_-]+)", url).group(1)
        if vid in failures:
            raise RuntimeError("Sign in to confirm you're not a bot")
        return {"view_count": views_by_id[vid], "title": "t",
                "tls_verified": True}
    return fetch


# --- Watchlist ---------------------------------------------------------------

def test_watchlist_only_tracked_handles_and_dedupes(tmp_path):
    base = str(tmp_path)
    _khabri_set(base)
    _seed_packet(base, "Random Creator", "RX100000001", "2026-12-01T00:00:00+00:00")
    _seed_packet(base, KHABRI, "KBR10000001", "2026-12-01T00:00:00+00:00",
                 url="https://www.youtube.com/shorts/KBR10000001")
    _seed_packet(base, KHABRI, "KBR10000001", "2026-12-02T00:00:00+00:00")
    watchlist = build_watchlist(base)
    assert [e["video_id"] for e in watchlist] == [
        "KBR10000001", "KBR10000002", "KBR10000003", "KBR10000004", "KBR10000005", "KBR1BREAK01"]
    assert all(e["creator_handle"] == KHABRI for e in watchlist)


def test_watchlist_ignores_non_video_kinds(tmp_path):
    base = str(tmp_path)
    _seed_packet(base, KHABRI, "KCMT0000001", "2026-12-01T00:00:00+00:00",
                 kind="comment")
    assert build_watchlist(base) == []


# --- Fetch stage ---------------------------------------------------------------

def test_fetch_stage_stores_series_and_respects_cap(tmp_path):
    base = str(tmp_path)
    _khabri_set(base)
    _soomro_set(base)
    views = {f"KBR1000000{i}": 100 for i in range(1, 6)}
    views.update({"KBR1BREAK01": 1000, **{f"SMR1000000{i}": 200 for i in range(1, 7)}})
    result = run_view_tracking_stage(
        base, fetch_fn=_stub_fetch(views), max_fetch=3, pace_s=0)
    assert result["watchlist_size"] == 12
    assert result["fetched"] == 3
    assert result["fetch_failed"] == []
    assert len(JsonlStore("view_series", base=base).read_all()) == 3
    # Second run picks up where the first stopped (least-recently-checked).
    result2 = run_view_tracking_stage(
        base, fetch_fn=_stub_fetch(views), max_fetch=3, pace_s=0)
    assert result2["fetched"] == 3
    assert len(JsonlStore("view_series", base=base).read_all()) == 6


def test_fetch_failure_is_reported_and_backed_off_not_a_flop(tmp_path):
    base = str(tmp_path)
    _seed_packet(base, KHABRI, "KBAD0000001", "2026-12-01T00:00:00+00:00")
    _seed_packet(base, KHABRI, "KOK00000001", "2026-12-02T00:00:00+00:00")
    fetch = _stub_fetch({"KBAD0000001": 1, "KOK00000001": 50}, failures={"KBAD0000001"})
    result = run_view_tracking_stage(
        base, fetch_fn=fetch, max_fetch=10, pace_s=0,
        now="2026-12-06T12:00:00+00:00")
    assert result["fetched"] == 1
    assert len(result["fetch_failed"]) == 1
    assert "KBAD0000001" in result["fetch_failed"][0]
    assert len(JsonlStore("view_series", base=base).read_all()) == 1
    # Same day: the failed video is backed off, the good one re-checks.
    result2 = run_view_tracking_stage(
        base, fetch_fn=fetch, max_fetch=10, pace_s=0,
        now="2026-12-06T13:00:00+00:00")
    assert result2["fetched"] == 1  # only KOK, KBAD still in backoff
    assert result2["fetch_failed"] == []
    # After 24h the backoff expires and KBAD is retried.
    result3 = run_view_tracking_stage(
        base, fetch_fn=fetch, max_fetch=10, pace_s=0,
        now="2026-12-07T13:00:00+00:00")
    assert len(result3["fetch_failed"]) == 1


def test_second_observation_is_a_new_series_row_view_delta(tmp_path):
    base = str(tmp_path)
    _seed_packet(base, KHABRI, "KBR10000001", "2026-12-01T00:00:00+00:00")
    fetch1 = _stub_fetch({"KBR10000001": 100})
    fetch2 = _stub_fetch({"KBR10000001": 250})
    run_view_tracking_stage(base, fetch_fn=fetch1, pace_s=0)
    run_view_tracking_stage(base, fetch_fn=fetch2, pace_s=0)
    rows = JsonlStore("view_series", base=base).read_all()
    assert [r["views"] for r in rows] == [100, 250]
    assert latest_series(base)["KBR10000001"]["views"] == 250


def test_covered_video_syncs_48h_then_7d_rows(tmp_path):
    base = str(tmp_path)
    _seed_packet(base, MITTI, "MIT10000001", "2026-11-20T00:00:00+00:00")
    JsonlStore("covered_videos", base=base).append({
        "video_id": "MIT10000001", "lead_id": "L1", "creator_handle": MITTI,
        "platform": "youtube",
        "source_url": "https://www.youtube.com/watch?v=M1",
        "covered_at": "2026-11-20T00:00:00+00:00",
        "baseline_median_views": 100,
    })
    _seed_series(base, "MIT10000001", MITTI, 80, "2026-11-23T00:00:00+00:00")
    result = run_view_tracking_stage(
        base, fetch_fn=_stub_fetch({"MIT10000001": 90}), max_fetch=0, pace_s=0)
    assert result["synced_48h"] == 1
    perf = JsonlStore("performance", base=base).read_all()
    assert len(perf) == 1 and perf[0]["views_48h"] == 80
    assert perf[0].get("views_7d") is None  # no 7d observation yet
    # A 7d-old observation syncs the 7d row.
    _seed_series(base, "MIT10000001", MITTI, 95, "2026-11-28T00:00:00+00:00")
    result2 = run_view_tracking_stage(
        base, fetch_fn=_stub_fetch({"MIT10000001": 95}), max_fetch=0, pace_s=0)
    assert result2["synced_7d"] == 1
    perf = JsonlStore("performance", base=base).read_all()
    assert perf[-1]["views_7d"] == 95


# --- Baselines + breakouts ---------------------------------------------------

def test_channel_baseline_needs_min_samples(tmp_path):
    base = str(tmp_path)
    _seed_packet(base, KHABRI, "KBR10000001", "2026-12-01T00:00:00+00:00")
    _seed_series(base, "KBR10000001", KHABRI, 100, "2026-12-06T12:00:00+00:00")
    assert channel_baselines(base) == {}
    assert detect_breakouts(base) == []


def test_detect_breakout_at_1_5x_median(tmp_path):
    base = str(tmp_path)
    _khabri_set(base)
    _soomro_set(base)
    _series_for_baselines(base)
    baselines = channel_baselines(base)
    assert baselines["khabri 2.0"] == 115.0
    assert baselines["soomro says"] == 207.5
    breakouts = detect_breakouts(base)
    assert [b["video_id"] for b in breakouts] == ["KBR1BREAK01"]
    assert breakouts[0]["ratio"] == pytest.approx(1000 / 115.0, rel=1e-3)


# --- Objective learning --------------------------------------------------------

def test_breakout_attributed_to_lead_via_cluster_boosts_it(tmp_path):
    base = str(tmp_path)
    _khabri_set(base)
    _soomro_set(base)
    _series_for_baselines(base)
    _seed_lead(base, lead_id="L1")
    _seed_cluster(base, "cluster-1", "L1", ["pkt-KBR1BREAK01"])
    result = apply_objective_learning(base)
    assert result["breakouts_found"] == 1
    assert result["breakouts_applied"] == 1
    weights = Weights(path=os.path.join(base, "weights.json"))
    assert weights.get("platform:youtube") == pytest.approx(1.10)
    assert weights.get("entity:fixture alpha") == pytest.approx(1.10)
    assert weights.get("temperature:outrage") == pytest.approx(1.10)
    rows = JsonlStore("breakouts", base=base).read_all()
    assert len(rows) == 1 and rows[0]["lead_id"] == "L1"
    # Re-run: the same breakout is never applied twice.
    again = apply_objective_learning(base)
    assert again["breakouts_applied"] == 0
    assert Weights(path=os.path.join(base, "weights.json")).get(
        "platform:youtube") == pytest.approx(1.10)


def test_unattributed_breakout_boosts_platform_only(tmp_path):
    base = str(tmp_path)
    _khabri_set(base)
    _soomro_set(base)
    _series_for_baselines(base)
    result = apply_objective_learning(base)
    assert result["breakouts_applied"] == 1
    weights = Weights(path=os.path.join(base, "weights.json"))
    assert weights.get("platform:youtube") == pytest.approx(1.10)
    assert weights.get("entity:fixture alpha") == 1.0
    rows = JsonlStore("breakouts", base=base).read_all()
    assert rows[0]["lead_id"] == ""


def test_convergence_boosts_multi_platform_lead_once(tmp_path):
    base = str(tmp_path)
    _seed_lead(base, lead_id="L2", entities=("Fixture Beta",),
               platforms=("youtube", "instagram"), temperature="",
               receipt_url="")
    result = apply_objective_learning(base)
    assert result["convergence_found"] == 1
    assert result["convergence_applied"] == 1
    weights = Weights(path=os.path.join(base, "weights.json"))
    assert weights.get("platform:instagram") == pytest.approx(1.02)
    assert weights.get("entity:fixture beta") == pytest.approx(1.02)
    assert weights.get("surface_count:2") == pytest.approx(1.02)
    again = apply_objective_learning(base)
    assert again["convergence_applied"] == 0
    assert Weights(path=os.path.join(base, "weights.json")).get(
        "platform:instagram") == pytest.approx(1.02)


def test_single_platform_lead_is_not_convergence(tmp_path):
    base = str(tmp_path)
    _seed_lead(base)
    result = apply_objective_learning(base)
    assert result["convergence_found"] == 0
    assert result["convergence_applied"] == 0
    assert not os.path.exists(os.path.join(base, "weights.json"))


def test_race_breakout_win_boosts_first_surface_once(tmp_path):
    base = str(tmp_path)
    _khabri_set(base)
    _soomro_set(base)
    _series_for_baselines(base)
    _seed_packet(base, MITTI, "MIT10000002", "2026-12-01T00:00:00+00:00")
    _seed_series(base, "MIT10000002", MITTI, 1000, "2026-12-06T12:00:00+00:00")
    JsonlStore("races", base=base).append({
        "story_id": "race-MIT10000002-khabri-2.0", "competitor": "Khabri 2.0",
        "competitor_upload_ts": "2026-12-02T00:00:00+00:00",
        "mittified_upload_ts": "2026-12-01T00:00:00+00:00",
        "lead_minutes": 1440.0, "win_loss": "win",
        "first_surface": "youtube", "match_tokens": ["fixture"],
        "recorded_at": "2026-12-06T00:00:00+00:00",
        "source": "learning-stage",
    })
    result = apply_objective_learning(base)
    assert result["race_breakouts_applied"] == 1
    weights = Weights(path=os.path.join(base, "weights.json"))
    # Breakout KBREAK (unattributed) x1.10 then race-breakout x1.10.
    assert weights.get("platform:youtube") == pytest.approx(1.10 * 1.10)
    again = apply_objective_learning(base)
    assert again["race_breakouts_applied"] == 0


def test_race_loss_never_boosts(tmp_path):
    base = str(tmp_path)
    _khabri_set(base)
    _series_for_baselines(base)
    _seed_packet(base, MITTI, "MIT10000003", "2026-12-02T00:00:00+00:00")
    _seed_series(base, "MIT10000003", MITTI, 1000, "2026-12-06T12:00:00+00:00")
    JsonlStore("races", base=base).append({
        "story_id": "race-MIT10000003-khabri-2.0", "competitor": "Khabri 2.0",
        "competitor_upload_ts": "2026-12-01T00:00:00+00:00",
        "mittified_upload_ts": "2026-12-02T00:00:00+00:00",
        "lead_minutes": -1440.0, "win_loss": "loss",
        "first_surface": "youtube", "match_tokens": ["fixture"],
        "recorded_at": "2026-12-06T00:00:00+00:00",
        "source": "learning-stage",
    })
    result = apply_objective_learning(base)
    assert result["race_breakouts_applied"] == 0


# --- Learning-stage integration ----------------------------------------------

def test_learning_stage_moves_weights_with_zero_decisions(tmp_path):
    base = str(tmp_path)
    _khabri_set(base)
    _soomro_set(base)
    _series_for_baselines(base)
    _seed_lead(base, lead_id="L1")
    _seed_cluster(base, "cluster-1", "L1", ["pkt-KBR1BREAK01"])
    result = run_learning_stage(base=base)
    assert result["decisions_seen"] == 0
    assert result["decisions_applied"] == 0
    assert result["weights_updated"] is True
    assert result["objective_learning"]["breakouts_applied"] == 1
    assert result["view_tracking"] is None  # no network by default
    assert Weights(path=os.path.join(base, "weights.json")).get(
        "platform:youtube") == pytest.approx(1.10)


def test_learning_stage_fetch_views_runs_tracking_then_learns(tmp_path):
    base = str(tmp_path)
    _khabri_set(base)
    _soomro_set(base)
    views = {f"KBR1000000{i}": 100 for i in range(1, 6)}
    views.update({"KBR1BREAK01": 1000, **{f"SMR1000000{i}": 200 for i in range(1, 7)}})
    result = run_learning_stage(
        base=base, fetch_views=True,
        fetch_fn=_stub_fetch(views))
    assert result["view_tracking"]["fetched"] == 12
    assert result["objective_learning"]["breakouts_applied"] == 1
    assert result["weights_updated"] is True


def test_learning_stage_still_honest_with_no_series(tmp_path):
    base = str(tmp_path)
    result = run_learning_stage(base=base)
    assert result["weights_updated"] is False
    assert result["objective_learning"]["breakouts_found"] == 0
    assert result["objective_learning"]["convergence_found"] == 0
    assert not os.path.exists(os.path.join(base, "weights.json"))


def test_no_tkinter_in_the_headless_learning_path():
    import sys
    for name in ("tkinter", "Tkinter"):
        assert name not in sys.modules
    import s10_learning.view_tracking  # noqa: F401
    import s10_learning.learning  # noqa: F401
    assert "tkinter" not in sys.modules
