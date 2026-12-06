"""Tests for pacing.py — task 7 (>= 2s per-host floor + jitter)."""

import random

import pytest
from conftest import FakeClock, RecordingSleeper
from pacing import Pacer


def _pacer():
    clock = FakeClock()
    sleeper = RecordingSleeper(clock)
    pacer = Pacer(clock=clock, sleep=sleeper, rng=random.Random(42))
    return pacer, clock, sleeper


def test_first_request_to_a_host_never_sleeps():
    pacer, _, sleeper = _pacer()
    assert pacer.wait("example.invalid") == 0.0
    assert sleeper.sleeps == []


def test_second_request_inside_floor_sleeps_the_remainder():
    pacer, clock, sleeper = _pacer()
    pacer.wait("example.invalid")
    clock.advance(0.5)
    slept = pacer.wait("example.invalid")
    assert slept == pytest.approx(1.5)
    assert sleeper.sleeps == [pytest.approx(1.5)]


def test_after_floor_passes_no_sleep():
    pacer, clock, _ = _pacer()
    pacer.wait("example.invalid")
    clock.advance(5.0)
    assert pacer.wait("example.invalid") == 0.0


def test_different_hosts_have_independent_floors():
    pacer, _, _ = _pacer()
    pacer.wait("a.invalid")
    assert pacer.wait("b.invalid") == 0.0  # other host is not throttled


def test_floor_below_two_seconds_is_refused():
    with pytest.raises(ValueError):
        Pacer(min_interval_s=1.0)


def test_interval_is_floor_plus_jitter():
    pacer, _, _ = _pacer()
    for _ in range(20):
        gap = pacer.next_interval_s()
        assert 2.0 <= gap <= 3.0


def test_cycle_and_backoff_delays():
    pacer, _, _ = _pacer()
    for _ in range(20):
        assert 3600.0 <= pacer.cycle_delay_s() <= 7200.0
        assert 1200.0 <= pacer.spike_delay_s() <= 1800.0
    assert pacer.stale_delay_s() == 86400.0
