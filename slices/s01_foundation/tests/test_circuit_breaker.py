"""Tests for circuit_breaker.py — task 9 (pause at first 429/captcha/blank)."""

import pytest
from circuit_breaker import CircuitBreaker, classify_response
from conftest import FakeClock


def test_classify_429():
    assert classify_response(429, {}, b"slow down") == "rate_limited"


def test_classify_retry_after_header():
    assert classify_response(200, {"Retry-After": "60"}, b"ok") == "rate_limited"


def test_classify_ratelimit_remaining_zero():
    assert classify_response(200, {"X-RateLimit-Remaining": "0"}, b"ok") == "rate_limited"


def test_classify_captcha_body():
    assert classify_response(200, {}, b"Please complete the captcha") == "captcha"
    assert classify_response(403, {}, b"unusual traffic from your network") == "captcha"


def test_classify_blank_200():
    assert classify_response(200, {}, b"   ") == "blank"
    assert classify_response(200, {}, b"") == "blank"


def test_classify_login_wall():
    assert classify_response(403, {}, b"Please sign in to continue") == "login_wall"
    assert classify_response(401, {}, b"unauthorized") == "login_wall"


def test_classify_ok_and_transport_error():
    assert classify_response(200, {}, b"<rss>data</rss>") == "ok"
    assert classify_response(0, {}, b"") == "error"


def _breaker(clock):
    return CircuitBreaker("youtube", cooldown_s=3600.0, clock=clock, state_path=None)


def test_first_429_trips_immediately():
    clock = FakeClock()
    breaker = _breaker(clock)
    breaker.record("rate_limited")
    assert breaker.allow() is False
    assert "rate_limited" in breaker.blocked_reason


def test_captcha_and_blank_also_trip():
    for reason in ("captcha", "blank"):
        breaker = _breaker(FakeClock())
        breaker.record(reason)
        assert breaker.allow() is False


def test_ok_and_transport_error_do_not_trip():
    breaker = _breaker(FakeClock())
    breaker.record("ok")
    breaker.record("error")
    assert breaker.allow() is True


def test_cooldown_then_single_probe_then_close():
    clock = FakeClock()
    breaker = _breaker(clock)
    breaker.record("rate_limited")
    clock.advance(3599)
    assert breaker.allow() is False  # still inside cooldown
    clock.advance(2)
    assert breaker.allow() is True  # half-open probe
    breaker.record("ok")
    assert breaker.allow() is True
    assert breaker.state.state == "closed"


def test_failure_during_probe_re_trips():
    clock = FakeClock()
    breaker = _breaker(clock)
    breaker.record("captcha")
    clock.advance(3601)
    assert breaker.allow() is True
    breaker.record("rate_limited")
    assert breaker.allow() is False
    assert breaker.state.trip_reason == "rate_limited"


def test_records_while_open_do_not_extend_pause():
    clock = FakeClock()
    breaker = _breaker(clock)
    breaker.record("rate_limited")
    tripped_at = breaker.state.tripped_at
    clock.advance(100)
    breaker.record("rate_limited")  # ignored while open
    assert breaker.state.tripped_at == tripped_at


def test_state_persists_across_instances(tmp_path):
    clock = FakeClock()
    path = str(tmp_path / "breaker.json")
    breaker = CircuitBreaker("x", cooldown_s=3600.0, clock=clock, state_path=path)
    breaker.record("blank")
    breaker2 = CircuitBreaker("x", cooldown_s=3600.0, clock=clock, state_path=path)
    assert breaker2.allow() is False
    assert breaker2.state.state == "open"
