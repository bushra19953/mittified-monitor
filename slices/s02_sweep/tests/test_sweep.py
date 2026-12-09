"""Task 13 tests — bounded sweep runner. Fixture adapters only."""

import json
import os

from mittified_monitor.core.models import AssetPacket
from sweep import RecordedSampleAdapter, SweepRunner

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")
NOW = "2026-12-01T08:00:00+00:00"


def _fixture_path():
    return os.path.join(FIXTURES, "sample_packets.jsonl")


def _read_jsonl(base, name):
    path = os.path.join(base, f"{name}.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class FailingAdapter:
    surface = "facebook"

    def poll(self, ctx):
        raise RuntimeError("simulated surface outage")


def test_bounded_pass_accepts_tagged_and_blocks_untagged(tmp_path):
    runner = SweepRunner(base=str(tmp_path))
    adapters = [
        RecordedSampleAdapter("youtube", _fixture_path()),
        RecordedSampleAdapter("instagram", _fixture_path()),
        RecordedSampleAdapter("x", _fixture_path()),
    ]
    report = runner.run(adapters, now=NOW)
    # 3 good packets accepted; the no-attribution x packet is blocked.
    assert report.total_packets == 3
    assert report.blocked == 1
    assert report.failed_surfaces == []
    assert [o.surface for o in report.outcomes] == ["youtube", "instagram", "x"]
    assert all(o.status == "ok" for o in report.outcomes)

    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 3
    assert all(p["source_url"] and p["creator_handle"] for p in stored)
    blocked = _read_jsonl(str(tmp_path), "blocked")
    assert len(blocked) == 1
    assert blocked[0]["packet_id"] == "pkt-noattr-001"
    assert "missing_attribution" in blocked[0]["blocked_reason"]

    snapshots = os.listdir(os.path.join(str(tmp_path), "snapshots"))
    assert len(snapshots) == 3  # one snapshot per accepted packet


def test_one_surface_failure_never_stalls_the_rest(tmp_path):
    runner = SweepRunner(base=str(tmp_path))
    adapters = [
        RecordedSampleAdapter("youtube", _fixture_path()),
        FailingAdapter(),
        RecordedSampleAdapter("x", _fixture_path()),
    ]
    report = runner.run(adapters, now=NOW)
    assert report.failed_surfaces == ["facebook"]
    assert report.total_packets == 2  # youtube 1 + x 1 (noattr blocked)
    assert report.blocked == 1


def test_total_item_budget_is_honoured(tmp_path):
    runner = SweepRunner(base=str(tmp_path), max_items_total=1)
    adapters = [
        RecordedSampleAdapter("youtube", _fixture_path()),
        RecordedSampleAdapter("instagram", _fixture_path()),
    ]
    report = runner.run(adapters, now=NOW)
    assert report.total_packets == 1
    assert report.outcomes[1].status == "skipped"
    assert "budget" in report.outcomes[1].reason


def test_per_surface_item_cap(tmp_path):
    runner = SweepRunner(base=str(tmp_path), max_items_per_surface=1)
    adapters = [RecordedSampleAdapter("x", _fixture_path())]
    report = runner.run(adapters, now=NOW)
    # x fixture has 2 packets (1 good + 1 unattributed); cap 1 takes the good one.
    assert report.total_packets == 1
    assert report.blocked == 0


def test_unknown_surface_is_skipped(tmp_path):
    class MysteryAdapter:
        surface = "myspace"

        def poll(self, ctx):
            return []

    runner = SweepRunner(base=str(tmp_path))
    report = runner.run([MysteryAdapter()], now=NOW)
    assert report.outcomes[0].status == "skipped"
    assert report.total_packets == 0


def test_repeat_pass_writes_zero_new_rows(tmp_path):
    # Defect 1 (tasks 13/18): a second sweep over the same fixture must
    # not re-store the same packet_id. Two separate runner instances,
    # mirroring two CLI invocations.
    adapters = [RecordedSampleAdapter("youtube", _fixture_path())]
    first = SweepRunner(base=str(tmp_path)).run(adapters, now=NOW)
    assert first.total_packets == 1
    assert first.duplicates == 0
    second = SweepRunner(base=str(tmp_path)).run(adapters, now=NOW)
    assert second.total_packets == 0
    assert second.duplicates == 1
    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 1
    assert stored[0]["packet_id"] == "pkt-alpha-001"


def test_duplicate_surface_adapter_runs_once(tmp_path):
    runner = SweepRunner(base=str(tmp_path))
    adapters = [
        RecordedSampleAdapter("youtube", _fixture_path()),
        RecordedSampleAdapter("youtube", _fixture_path()),
    ]
    report = runner.run(adapters, now=NOW)
    assert len(report.outcomes) == 1
    assert report.total_packets == 1


def test_two_feeds_same_surface_both_run(tmp_path):
    """Two different feeds on one surface (e.g. two YouTube channels)
    must both be polled — the per-surface guard is per source, not per
    surface name. Proven live: the Khabri 2.0 feed was silently skipped
    while Mittified's ran."""
    from rss import RssAdapter

    with open(os.path.join(FIXTURES, "sample_rss.xml"), "rb") as f:
        alpha = f.read()
    beta = alpha.replace(b"alpha100", b"beta100").replace(
        b"alpha101", b"beta101").replace(
        b"Creator Alpha", b"Creator Beta").replace(
        b"creator_alpha", b"creator_beta")
    adapters = [
        RssAdapter("https://www.example.com/feed/alpha", surface="youtube",
                   opener=lambda url: alpha, sleep=lambda s: None,
                   min_interval_s=0),
        RssAdapter("https://www.example.com/feed/beta", surface="youtube",
                   opener=lambda url: beta, sleep=lambda s: None,
                   min_interval_s=0),
    ]
    report = SweepRunner(base=str(tmp_path)).run(adapters, now=NOW)
    assert len(report.outcomes) == 2
    assert report.total_packets == 4
    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 4
    assert {r["creator_handle"] for r in stored} == {
        "creator_alpha", "creator_beta"}


# --- Pillar 1 close-out wiring (tasks 2, 15, 19, 20) ---------------------

# NOTE: `sweep` inserts the slices/ dir on sys.path at import time, so
# the sibling s01 module imports below work in this test context too.
from s01_foundation.sessions import IsolatedSession, SessionExpired  # noqa: E402


class ExpiringAdapter:
    """Adapter whose session dies mid-poll (task 2 simulation)."""

    surface = "youtube"

    def __init__(self):
        self.polled = 0

    def poll(self, ctx):
        self.polled += 1
        raise SessionExpired("isolated session expired mid-poll")


def _rss_fallback_adapter(feed_bytes):
    from rss import RssAdapter

    return RssAdapter("https://www.example.com/feed/alpha", surface="youtube",
                      opener=lambda url: feed_bytes, sleep=lambda s: None,
                      min_interval_s=0)


def test_session_expiry_mid_poll_falls_back_and_sweep_continues(tmp_path):
    """Task 2: a session dying mid-poll switches the surface to its
    unauthenticated fallback (RSS) and the sweep continues — the x
    adapter after it still runs."""
    with open(os.path.join(FIXTURES, "sample_rss.xml"), "rb") as f:
        feed = f.read()
    session = IsolatedSession(profile_dir=str(tmp_path / "sessions"))
    runner = SweepRunner(
        base=str(tmp_path), session=session,
        fallback_adapters={"youtube": _rss_fallback_adapter(feed)})
    expiring = ExpiringAdapter()
    report = runner.run(
        [expiring, RecordedSampleAdapter("x", _fixture_path())], now=NOW)
    assert expiring.polled == 1
    assert report.fallbacks == ["youtube"]
    assert report.failed_surfaces == []
    # 2 RSS fallback packets + 1 x fixture packet; the unattributed x
    # packet is still blocked exactly as in a normal pass.
    assert report.total_packets == 3
    assert report.blocked == 1
    outcome = [o for o in report.outcomes if o.surface == "youtube"][0]
    assert outcome.status == "ok" and outcome.packets == 2
    assert "session expired" in outcome.reason
    assert "rss" in outcome.reason
    assert "no login" in outcome.reason


def test_session_expiry_pre_poll_without_fallback_adapter(tmp_path):
    """Task 2: the pre-poll expiry predicate skips the login-gated
    adapter, records the unauthenticated plan, and the sweep goes on."""
    runner = SweepRunner(
        base=str(tmp_path),
        session_expired=lambda surface: surface == "x")
    report = runner.run(
        [RecordedSampleAdapter("youtube", _fixture_path()),
         RecordedSampleAdapter("x", _fixture_path())], now=NOW)
    assert report.fallbacks == ["x"]
    assert report.total_packets == 1  # youtube only; x fell back
    outcome = [o for o in report.outcomes if o.surface == "x"][0]
    assert outcome.status == "ok" and outcome.packets == 0
    assert "session expired" in outcome.reason
    assert "public_search" in outcome.reason  # x fallback mode
    assert "no fallback adapter" in outcome.reason


def test_prune_clip_cache_runs_as_sweep_post_step(tmp_path):
    """Task 15: every sweep ends by pruning stale clip caches on the
    retention window — the old rejected file is deleted, the fresh one
    and the pass itself are untouched."""
    cache = tmp_path / "clip_cache"
    cache.mkdir()
    stale = cache / "old_rejected.mp4"
    stale.write_text("clip bytes", encoding="utf-8")
    fresh = cache / "new_rejected.mp4"
    fresh.write_text("clip bytes", encoding="utf-8")
    with open(cache / "manifest.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({"file": "old_rejected.mp4", "kind": "cache",
                            "story_status": "rejected",
                            "created_at": "2026-10-01T00:00:00+00:00"}) + "\n")
        f.write(json.dumps({"file": "new_rejected.mp4", "kind": "cache",
                            "story_status": "rejected",
                            "created_at": "2026-11-25T00:00:00+00:00"}) + "\n")
    report = SweepRunner(base=str(tmp_path), retention_days=30).run(
        [RecordedSampleAdapter("youtube", _fixture_path())], now=NOW)
    assert report.total_packets == 1
    assert report.pruned_clips == 1
    assert not stale.exists()
    assert fresh.exists()


def test_handle_pruner_runs_in_cycle(tmp_path):
    """Task 19: scheduler states feed the dead-handle pruner after the
    pass — the 3-zero-cycle instagram handle is pruned and cold-logged,
    the active youtube handle is kept and its counter reset."""
    import random

    from config import default_config
    from schedule import CycleScheduler, HandleState

    cfg = default_config()
    state_path = str(tmp_path / "handle_states.json")
    scheduler = CycleScheduler(cfg, state_path=state_path,
                               rng=random.Random(7))
    scheduler.save_states([
        HandleState(handle="dead_ig", surface="instagram",
                    consecutive_zero_cycles=3, mentions_in_window=0,
                    last_poll_at="2026-12-01T08:00:00+00:00"),
        HandleState(handle="live_yt", surface="youtube",
                    consecutive_zero_cycles=0, mentions_in_window=0,
                    last_poll_at="2026-12-01T08:00:00+00:00"),
    ])
    # Only a youtube adapter runs: instagram sees zero activity, so the
    # dead handle's count grows to 4 and it is pruned; youtube activity
    # resets the live handle's counter.
    runner = SweepRunner(base=str(tmp_path), scheduler=scheduler)
    report = runner.run(
        [RecordedSampleAdapter("youtube", _fixture_path())], now=NOW)
    assert report.total_packets == 1
    assert report.pruned_handles == ["dead_ig"]
    kept = scheduler.load_states()
    assert [s.handle for s in kept] == ["live_yt"]
    assert kept[0].consecutive_zero_cycles == 0
    cold = _read_jsonl(str(tmp_path), "cold_handles")
    assert len(cold) == 1 and cold[0]["handle"] == "dead_ig"
    assert "4 consecutive zero-activity cycles" in cold[0]["reason"]


def test_raw_backup_stored_for_kept_packets(tmp_path):
    """Task 20: every kept packet gets a write-once raw backup through
    the wired path — store + verify round-trip, and a repeat pass
    stores neither a packet nor a second backup."""
    from raw_backup import RawBackupStore

    report = SweepRunner(base=str(tmp_path)).run(
        [RecordedSampleAdapter("youtube", _fixture_path())], now=NOW)
    assert report.raw_backups == 1
    assert report.raw_backup_errors == 0
    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 1
    assert stored[0]["packet_id"] == "pkt-alpha-001"
    assert stored[0]["raw_path"].endswith("pkt-alpha-001.json")
    assert os.path.exists(stored[0]["raw_path"])
    store = RawBackupStore(base=str(tmp_path))
    assert store.verify("pkt-alpha-001") is True
    assert json.loads(store.read("pkt-alpha-001"))["packet_id"] \
        == "pkt-alpha-001"
    second = SweepRunner(base=str(tmp_path)).run(
        [RecordedSampleAdapter("youtube", _fixture_path())], now=NOW)
    assert second.total_packets == 0 and second.raw_backups == 0
    assert len(_read_jsonl(str(tmp_path), "raw_backup_manifest")) == 1


def test_changed_item_same_id_is_not_reingested(tmp_path):
    """Task 18: dedup suffices without the ChangeDetector on the runner
    path. A packet id is a stable hash of surface + video id + URL, so
    an item whose title changed (but id did not) is still skipped — the
    store never gains a second row for one id, changed or not."""
    from rss import RssAdapter

    with open(os.path.join(FIXTURES, "sample_rss.xml"), "rb") as f:
        feed = f.read()
    changed = feed.replace(b"Creator Alpha tries the new format",
                           b"Creator Alpha tries the NEW format")
    first = SweepRunner(base=str(tmp_path)).run(
        [_rss_fallback_adapter(feed)], now=NOW)
    assert first.total_packets == 2
    second = SweepRunner(base=str(tmp_path)).run(
        [_rss_fallback_adapter(changed)], now=NOW)
    assert second.total_packets == 0
    assert second.duplicates == 2
    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 2
    assert stored[0]["text"] == "Creator Alpha tries the new format"


# --- Source priority (Bushra, 2026-12-09) -------------------------------
# YouTube > Instagram > TikTok > X > Facebook > News > Reddit >
# Podcasts. The runner sorts adapters into this order, so a binding
# budget cuts the lowest-priority surfaces first, and an attention
# map can no longer pull a low-priority surface ahead of a higher
# one. Fake clock only: the runner reads time.monotonic() from the
# sweep module namespace, so the tests replace that binding (the real
# time module is untouched elsewhere).

import types

import sweep as sweep_module
from sweep import SURFACE_PRIORITY


class _ClockAdapter:
    """Fake adapter: advances the fake clock on poll, returns no packets."""

    def __init__(self, surface, clock, advance_s=200.0):
        self.surface = surface
        self._clock = clock
        self._advance = advance_s

    def poll(self, ctx):
        self._clock["t"] += self._advance
        return []


def _fake_clock(monkeypatch, clock):
    fake_time = types.SimpleNamespace(monotonic=lambda: clock["t"])
    monkeypatch.setattr(sweep_module, "time", fake_time)


def test_binding_time_budget_cuts_lowest_priority_first(tmp_path,
                                                        monkeypatch):
    """A binding 900s budget skips news/reddit/podcasts, never YouTube.

    Adapters are handed in REVERSE priority order to prove the runner
    sorts them: each poll advances the fake clock 200s, so after the
    first five surfaces the budget is spent and the last three are
    skipped with "time budget reached".
    """
    clock = {"t": 0.0}
    _fake_clock(monkeypatch, clock)
    adapters = [_ClockAdapter(s, clock) for s in reversed(SURFACE_PRIORITY)]
    report = SweepRunner(base=str(tmp_path), time_budget_s=900).run(
        adapters, now=NOW)
    served = [o.surface for o in report.outcomes if o.status == "ok"]
    skipped = [o.surface for o in report.outcomes
               if o.status == "skipped"]
    assert served == ["youtube", "instagram", "tiktok", "x", "facebook"]
    assert skipped == ["news", "reddit", "podcasts"]
    assert all("time budget reached" in o.reason
               for o in report.outcomes if o.status == "skipped")


def test_attention_map_cannot_reorder_priority(tmp_path):
    """An attention map favouring podcasts cannot jump it over YouTube.

    Podcasts at a 20-minute interval and YouTube at 1440 used to sort
    podcasts first (interval-only sort). Priority is primary now; the
    interval is only the tiebreak within a surface.
    """
    attention_map = {
        "podcasts": {"poll_interval_min": 20, "budget_share": 0.9},
        "youtube": {"poll_interval_min": 1440, "budget_share": 0.01},
    }
    adapters = [_ClockAdapter(s, {"t": 0.0}, advance_s=0.0)
                for s in reversed(SURFACE_PRIORITY)]
    report = SweepRunner(base=str(tmp_path),
                         attention_map=attention_map).run(adapters, now=NOW)
    assert [o.surface for o in report.outcomes] == SURFACE_PRIORITY


def test_stories_adapters_stay_first_under_priority_sort(tmp_path):
    """Stories adapters sort ahead of every feed, whatever the map says.

    Fake loader/opener only — no network. The IG loader returns a
    profile and zero stories; the FB opener returns an empty bucket.
    """
    from stories import FacebookStoriesAdapter, InstagramStoriesAdapter

    class _FakeProfile:
        userid = 12345
        is_private = False

    class _FakeLoader:
        def profile(self, handle):
            return _FakeProfile()

        def get_stories(self, userids):
            return []

    _fb_empty = ('<html><body>"story_bucket":{"nodes":['
                 '{"should_show_close_friend_badge":false,'
                 '"id":"111222333444555","first_story_to_show":null}]},'
                 '"is_additional_profile_plus":true</body></html>')
    stories = [FacebookStoriesAdapter(opener=lambda url: _fb_empty),
               InstagramStoriesAdapter(["duckybhai"], loader=_FakeLoader())]
    feeds = [_ClockAdapter(s, {"t": 0.0}, advance_s=0.0)
             for s in ("youtube", "podcasts")]
    report = SweepRunner(base=str(tmp_path)).run(
        feeds + stories, now=NOW)
    order = [o.surface for o in report.outcomes]
    # Stories stay first as a block, ordered by priority within it
    # (instagram ahead of facebook), then the feeds in priority order.
    assert order[:2] == ["instagram", "facebook"]
    assert order[2:] == ["youtube", "podcasts"]
