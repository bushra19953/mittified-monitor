"""Task 18 tests — jittered delta cycles."""

import random
from datetime import datetime, timedelta, timezone

from config import default_config
from schedule import CycleScheduler, HandleState

NOW = datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc)


def scheduler(seed=7):
    return CycleScheduler(default_config(), rng=random.Random(seed))


def test_normal_delay_is_jittered_1_to_2_hours():
    sched = scheduler()
    state = HandleState(handle="creator_alpha", surface="youtube")
    delays = {sched.next_delay(state) for _ in range(20)}
    assert len(delays) > 1  # jittered, not a fixed value
    for delay in delays:
        assert timedelta(minutes=60) <= delay <= timedelta(minutes=120)


def test_spike_delay_is_20_to_30_minutes():
    sched = scheduler()
    state = HandleState(handle="creator_alpha", surface="youtube", spike=True)
    for _ in range(20):
        delay = sched.next_delay(state)
        assert timedelta(minutes=20) <= delay <= timedelta(minutes=30)


def test_stale_handle_backs_off_24h():
    sched = scheduler()
    state = HandleState(handle="creator_alpha", surface="youtube",
                        consecutive_zero_cycles=2)
    assert sched.next_delay(state) == timedelta(hours=24)
    state.consecutive_zero_cycles = 5
    assert sched.next_delay(state) == timedelta(hours=24)


def test_record_outcome_resets_counter_on_activity():
    sched = scheduler()
    state = HandleState(handle="creator_alpha", surface="youtube",
                        consecutive_zero_cycles=2)
    sched.record_outcome(state, activity_count=3, mentions=1, now=NOW)
    assert state.consecutive_zero_cycles == 0
    assert state.mentions_in_window == 1
    assert state.last_poll_at == "2026-12-01T08:00:00+00:00"
    assert state.next_poll_at != ""


def test_record_outcome_increments_zero_counter():
    sched = scheduler()
    state = HandleState(handle="creator_alpha", surface="youtube")
    sched.record_outcome(state, activity_count=0, mentions=0, now=NOW)
    assert state.consecutive_zero_cycles == 1
    sched.record_outcome(state, activity_count=0, mentions=0,
                         now=NOW + timedelta(hours=2))
    assert state.consecutive_zero_cycles == 2


def test_due_returns_only_due_handles():
    sched = scheduler()
    due = HandleState(handle="creator_alpha", surface="youtube",
                      next_poll_at="2026-12-01T07:00:00+00:00")
    future = HandleState(handle="creator_beta", surface="x",
                         next_poll_at="2026-12-01T12:00:00+00:00")
    never = HandleState(handle="creator_gamma", surface="tiktok")
    assert sched.due([due, future, never], now=NOW) == [due, never]


def test_state_round_trips_through_json(tmp_path):
    path = str(tmp_path / "cycle_state.json")
    sched = CycleScheduler(default_config(), state_path=path,
                           rng=random.Random(1))
    states = [HandleState(handle="creator_alpha", surface="youtube",
                          consecutive_zero_cycles=1)]
    sched.save_states(states)
    loaded = sched.load_states()
    assert len(loaded) == 1
    assert loaded[0].handle == "creator_alpha"
    assert loaded[0].consecutive_zero_cycles == 1
