"""Tests for task 48 wiring — the attention map must actually change
polling behaviour, not just be computed.

Proves end to end, on scratch data only (pytest tmp_path, never
data_live):
  1. Pacer (s01 pacing): a first-break leader's cycle delay drops to
     ~its attention interval (~20 min); a zero-break surface backs off
     to ~24h.
  2. SweepRunner (s02 sweep): apply_attention(ledger) persists
     attention.json, fast surfaces poll first with a bigger per-surface
     cap, and every outcome carries the interval in force.
  3. A fresh runner on the same data dir reloads attention.json, so the
     earned interval survives to the next sweep without a new ledger.
"""

import json
import random
from datetime import datetime, timedelta, timezone

from mittified_monitor.core.models import AssetPacket, to_dict, utcnow
from s01_foundation.pacing import Pacer
from s02_sweep.sweep import RecordedSampleAdapter, SweepRunner
from s05_spillover.attention import (
    ATTENTION_FILENAME,
    load_attention,
    shift_attention,
)
from s05_spillover.origin_trace import save_ledger
from s05_spillover.textutil import to_iso

NOW = "2026-12-01T08:00:00+00:00"


def _ledger():
    """4 recent stories: tiktok broke 3 first (rate 0.75), instagram 1
    (rate 0.25, exactly at the fast bar), youtube none."""
    now = datetime.now(timezone.utc)
    entries = []
    for i, platform in enumerate(
            ["tiktok", "tiktok", "tiktok", "instagram"]):
        entries.append({
            "platform": platform,
            "story_id": f"s{i + 1}",
            "at": to_iso(now - timedelta(hours=i + 1)),
        })
    return entries


def _fixture(tmp_path, surface, n=5):
    path = tmp_path / f"{surface}.jsonl"
    with open(path, "w", encoding="utf-8") as f:
        for i in range(n):
            packet = AssetPacket(
                packet_id=f"pkt-{surface}-{i}",
                source_url=f"https://www.example.com/{surface}/{i}",
                captured_at=NOW,
                creator_handle=f"creator_{surface}",
                platform=surface,
                kind="post",
                text=f"Creator {surface} post {i}",
                metrics={},
            )
            f.write(json.dumps(to_dict(packet)) + "\n")
    return str(path)


def _stored(base, surface):
    path = f"{base}/packets.jsonl"
    try:
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        return []
    return [r for r in rows if r.get("platform") == surface]


# --- 1. Pacer honours the attention map -----------------------------------

def test_pacer_cycle_delay_follows_attention_interval():
    attention_map = shift_attention(_ledger())
    assert attention_map["tiktok"]["poll_interval_min"] == 20
    assert attention_map["youtube"]["poll_interval_min"] == 1440
    pacer = Pacer(rng=random.Random(7), attention_map=attention_map)
    assert pacer.interval_min_for("tiktok") == 20
    assert pacer.interval_min_for("youtube") == 1440
    assert pacer.interval_min_for("news") == 1440
    for _ in range(10):
        assert 1080.0 <= pacer.cycle_delay_s(surface="tiktok") <= 1320.0
        assert 77760.0 <= pacer.cycle_delay_s(surface="youtube") <= 95040.0
    # A surface with no attention entry, and a map-less pacer, keep the
    # old jittered 1-2h cadence.
    assert 3600.0 <= pacer.cycle_delay_s(surface="myspace") <= 7200.0
    plain = Pacer(rng=random.Random(7))
    assert plain.interval_min_for("tiktok") is None
    assert 3600.0 <= plain.cycle_delay_s() <= 7200.0


def test_pacer_apply_attention_accepts_plain_minutes_map():
    pacer = Pacer(rng=random.Random(7))
    pacer.apply_attention({"tiktok": 20, "youtube": 1440})
    assert 1080.0 <= pacer.cycle_delay_s(surface="tiktok") <= 1320.0


# --- 2. SweepRunner applies the map in a real run --------------------------

def test_sweep_runner_applies_attention_end_to_end(tmp_path):
    base = str(tmp_path)
    fixtures = {s: _fixture(tmp_path, s) for s in
                ("youtube", "instagram", "tiktok")}
    runner = SweepRunner(base=base, max_items_per_surface=2,
                         max_items_total=50)
    attention_map = runner.apply_attention(_ledger())
    assert attention_map["tiktok"]["poll_interval_min"] == 20
    assert attention_map["youtube"]["poll_interval_min"] == 1440
    # Persisted for the next invocation.
    persisted = load_attention(f"{base}/{ATTENTION_FILENAME}")
    assert persisted["tiktok"]["poll_interval_min"] == 20
    assert persisted["youtube"]["poll_interval_min"] == 1440

    # Adapters listed slow-first on purpose. Priority order is primary
    # now (Bushra, 2026-12-09): the run order is YouTube > Instagram >
    # TikTok whatever the intervals say — the attention map still sets
    # each outcome's poll interval and scales the per-surface cap, it
    # just can no longer pull a low-priority surface ahead of a
    # higher-priority one.
    adapters = [RecordedSampleAdapter(s, fixtures[s]) for s in
                ("youtube", "instagram", "tiktok")]
    report = runner.run(adapters, now=NOW)
    assert [o.surface for o in report.outcomes] == [
        "youtube", "instagram", "tiktok"]
    by_surface = {o.surface: o for o in report.outcomes}
    assert by_surface["tiktok"].poll_interval_min == 20
    assert by_surface["instagram"].poll_interval_min == 20
    assert by_surface["youtube"].poll_interval_min == 1440
    # Budget shares scale the per-surface cap (base 2): tiktok share 0.4
    # -> cap 5, instagram 0.2 -> cap 2, youtube 0.1 -> cap 1.
    assert len(_stored(base, "tiktok")) == 5
    assert len(_stored(base, "instagram")) == 2
    assert len(_stored(base, "youtube")) == 1
    assert report.total_packets == 8


def test_fresh_runner_reloads_persisted_attention(tmp_path):
    base = str(tmp_path)
    fixtures = {s: _fixture(tmp_path, s) for s in ("youtube", "tiktok")}
    # Task-48 wiring contract: the persisted first-break ledger is the
    # source of truth — a run recomputes the map from it after every
    # pass, so the ledger the map was applied from must be the persisted
    # one, or the run's own recorded breaks (the fixtures carry new
    # stories) replace the manually applied map at the end of the run.
    ledger = _ledger()
    save_ledger(f"{base}/first_breaks.json", ledger)
    first = SweepRunner(base=base, max_items_per_surface=2,
                        max_items_total=50)
    first.apply_attention(ledger)
    # `now` is real-now (not the fixed NOW): the breaks this run records
    # must stay inside the 7-day attention window whenever the test runs.
    now = utcnow()
    first.run([RecordedSampleAdapter(s, fixtures[s]) for s in
               ("youtube", "tiktok")], now=now)

    # The run recorded the fixtures' new stories (tiktok 5, youtube 1),
    # so the recomputed map is: tiktok 8/10 -> 20 min, youtube 1/10 and
    # instagram 1/10 -> 90 min baseline. A new runner, no ledger handed
    # in, reloads exactly that map from attention.json.
    second = SweepRunner(base=base, max_items_per_surface=2,
                         max_items_total=50)
    assert second.poll_interval_min("tiktok") == 20
    assert second.poll_interval_min("youtube") == 90
    report = second.run(
        [RecordedSampleAdapter(s, fixtures[s]) for s in
         ("youtube", "tiktok")], now=now)
    by_surface = {o.surface: o for o in report.outcomes}
    assert by_surface["tiktok"].poll_interval_min == 20
    assert by_surface["youtube"].poll_interval_min == 90
    # Repeat pass: the 6 packets from run one are duplicates — but
    # youtube's cap grew 1 -> 2 because it earned a break, so one more
    # youtube packet is accepted (the cap-scaling behaviour the map
    # exists for). The dedup rule itself still holds: no packet_id is
    # ever stored twice.
    assert report.total_packets == 1
    assert report.duplicates == 6  # 5 tiktok + 1 youtube from run one


def test_runner_without_attention_keeps_baseline_behaviour(tmp_path):
    base = str(tmp_path)
    fixture = _fixture(tmp_path, "youtube", n=3)
    runner = SweepRunner(base=base, max_items_per_surface=2,
                         max_items_total=50)
    assert runner.poll_interval_min("youtube") == 90
    report = runner.run([RecordedSampleAdapter("youtube", fixture)],
                        now=NOW)
    assert report.outcomes[0].poll_interval_min == 90
    assert report.total_packets == 2  # plain cap, no scaling
