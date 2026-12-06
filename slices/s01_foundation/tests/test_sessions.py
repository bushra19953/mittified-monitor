"""Tests for sessions.py — tasks 2 and 3 (account independence, isolation)."""

import os

import pytest
from sessions import (
    AssetIsolationError,
    IsolatedSession,
    fallback_plan,
    guard_real_profile_path,
    isolated_profile_dir,
    validate_storage_state,
)


def test_isolated_dir_lives_under_data_dir():
    path = isolated_profile_dir()
    assert "sessions" in path and "isolated" in path
    assert os.path.isdir(path)


def test_guard_refuses_real_chrome_profile():
    with pytest.raises(AssetIsolationError):
        guard_real_profile_path(
            r"C:\Users\someone\AppData\Local\Google\Chrome\User Data\Default"
        )


def test_guard_refuses_real_firefox_profile():
    with pytest.raises(AssetIsolationError):
        guard_real_profile_path(
            os.path.join(os.path.expanduser("~"),
                         ".mozilla", "firefox", "Profiles", "abc.default")
        )


def test_guard_refuses_real_edge_profile():
    with pytest.raises(AssetIsolationError):
        guard_real_profile_path(
            r"C:\Users\someone\AppData\Local\Microsoft\Edge\User Data\Default"
        )


def test_guard_allows_isolated_dir():
    guard_real_profile_path(isolated_profile_dir())  # no raise


def test_save_and_load_roundtrip():
    session = IsolatedSession.new(created_at="2026-12-06T00:00:00Z")
    state = {"cookies": [{"name": "prefs", "value": "x", "domain": "example.invalid"}],
             "origins": []}
    session.save(state)
    assert session.load() == state


def test_load_missing_state_is_empty():
    session = IsolatedSession.new()
    assert session.load() == {}


def test_save_refuses_real_youtube_auth_cookie():
    session = IsolatedSession.new()
    bad = {"cookies": [{"name": "SID", "value": "secret", "domain": ".youtube.com"}]}
    with pytest.raises(AssetIsolationError):
        session.save(bad)


def test_save_refuses_real_meta_auth_cookie():
    session = IsolatedSession.new()
    bad = {"cookies": [{"name": "c_user", "value": "1", "domain": ".facebook.com"}]}
    with pytest.raises(AssetIsolationError):
        session.save(bad)


def test_save_refuses_real_google_auth_cookie():
    with pytest.raises(AssetIsolationError):
        validate_storage_state(
            {"cookies": [{"name": "HSID", "value": "v", "domain": "google.com"}]}
        )


def test_benign_cookies_pass():
    validate_storage_state(
        {"cookies": [{"name": "theme", "value": "dark", "domain": "example.invalid"}]}
    )


def test_fallback_plan_never_uses_login():
    for platform in ("youtube", "instagram", "x", "facebook", "tiktok", "news"):
        plan = fallback_plan(platform)
        assert "login" not in plan["mode"]
        assert "no login" in plan["note"]


def test_expired_fallback_marks_session_expired():
    session = IsolatedSession.new()
    plan = session.expired_fallback("youtube")
    assert plan["session_expired"] is True
    assert plan["mode"] == "rss"
