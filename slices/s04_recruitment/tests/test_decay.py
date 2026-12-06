"""Tests for task 36 — quiet creators decay out of active scanning."""

from fixtures import NOW, node, ts
from recruitment.decay import decay_quiet_creators, is_quiet


def test_active_quiet_past_seven_days_demotes():
    n = node("n1", state="active", last_seen_days_ago=8)
    assert decay_quiet_creators([n], {}, NOW) == [("n1", "active", "demoted")]


def test_active_quiet_exactly_seven_days_stays():
    n = node("n1", state="active", last_seen_days_ago=7)
    assert decay_quiet_creators([n], {}, NOW) == []


def test_demoted_quiet_past_fourteen_days_goes_cold():
    n = node("n1", state="demoted", last_seen_days_ago=15)
    assert decay_quiet_creators([n], {}, NOW) == [("n1", "demoted", "cold")]


def test_demoted_quiet_between_seven_and_fourteen_stays_demoted():
    n = node("n1", state="demoted", last_seen_days_ago=10)
    assert decay_quiet_creators([n], {}, NOW) == []


def test_active_recent_stays_active():
    n = node("n1", state="active", last_seen_days_ago=2)
    assert decay_quiet_creators([n], {}, NOW) == []


def test_explicit_activity_record_overrides_last_seen():
    n = node("n1", state="active", last_seen_days_ago=30)
    activity = {"n1": ts(1)}  # yielded yesterday despite old last_seen
    assert decay_quiet_creators([n], activity, NOW) == []


def test_no_activity_evidence_is_left_untouched():
    n = node("n1", state="active", last_seen_days_ago=0)
    n.last_seen_at = ""
    assert decay_quiet_creators([n], {}, NOW) == []


def test_cold_and_probation_nodes_untouched():
    cold = node("c1", state="cold", last_seen_days_ago=60)
    prob = node("p1", state="probation", last_seen_days_ago=60)
    assert decay_quiet_creators([cold, prob], {}, NOW) == []


def test_is_quiet_helper():
    n = node("n1", state="active", last_seen_days_ago=9)
    assert is_quiet(n, {}, NOW) is True
    assert is_quiet(n, {}, NOW, quiet_days=10) is False
