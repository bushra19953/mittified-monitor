"""Tests: alert hysteresis (task 73)."""

import pytest

from s08_scoring.hysteresis import ALERTING, IDLE, AlertHysteresis, HysteresisState


def test_trigger_must_exceed_clear():
    with pytest.raises(ValueError):
        AlertHysteresis(trigger=4, clear=4)
    with pytest.raises(ValueError):
        AlertHysteresis(trigger=3, clear=5)


def test_stays_idle_below_trigger():
    h = AlertHysteresis(trigger=10, clear=4)
    assert h.update(9.9) == IDLE
    assert h.is_alerting is False


def test_triggers_at_threshold_and_holds_between():
    h = AlertHysteresis(trigger=10, clear=4)
    assert h.update(10) == ALERTING
    assert h.update(9) == ALERTING  # between clear and trigger: holds
    assert h.update(4) == ALERTING  # clear is strict: value < clear to clear
    assert h.update(3.9) == IDLE


def test_retrigger_counts_each_firing():
    h = AlertHysteresis(trigger=10, clear=4)
    h.update(10)
    h.update(0)
    h.update(11)
    assert h.state.trigger_count == 2


def test_state_round_trips_through_dict():
    h = AlertHysteresis(trigger=10, clear=4)
    h.update(12, at="2026-12-01T10:00:00+00:00")
    restored = AlertHysteresis(trigger=10, clear=4,
                               state=HysteresisState.from_dict(h.state.to_dict()))
    assert restored.is_alerting is True
    assert restored.state.triggered_at == "2026-12-01T10:00:00+00:00"
    assert restored.update(0) == IDLE
