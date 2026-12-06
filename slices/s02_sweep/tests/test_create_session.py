"""create_session.py tests — offline, no browser library needed.

The script's browser import is lazy (inside main), so these tests
exercise the pure parts with fakes: login detection from a cookie
list, saving + validating a storage state from an already-logged-in
context, data-dir resolution, and CLI error paths. No credential
appears anywhere here — the fake cookies use fixture values only.
"""

import json
import os
from pathlib import Path

import pytest

import create_session
from sessions import load_session_state


def _write_state_file(path, cookies):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"cookies": cookies, "origins": []}),
                    encoding="utf-8")
    return str(path)


def test_site_logged_in_matches_session_cookie():
    ig = [{"name": "sessionid", "value": "x",
           "domain": ".instagram.com", "path": "/"}]
    assert create_session.site_logged_in(ig, "instagram") is True
    assert create_session.site_logged_in(ig, "facebook") is False
    fb = [{"name": "c_user", "value": "x",
           "domain": ".facebook.com", "path": "/"}]
    assert create_session.site_logged_in(fb, "facebook") is True
    assert create_session.site_logged_in(fb, "instagram") is False


def test_site_logged_in_rejects_wrong_name_or_domain():
    wrong_name = [{"name": "session", "value": "x",
                   "domain": ".instagram.com", "path": "/"}]
    assert create_session.site_logged_in(wrong_name, "instagram") is False
    wrong_domain = [{"name": "sessionid", "value": "x",
                     "domain": ".example.com", "path": "/"}]
    assert create_session.site_logged_in(wrong_domain, "instagram") is False
    assert create_session.site_logged_in([], "instagram") is False
    assert create_session.site_logged_in(
        ["not-a-dict"], "instagram") is False


def test_site_logged_in_accepts_subdomain_cookie():
    cookies = [{"name": "sessionid", "value": "x",
                "domain": "www.instagram.com", "path": "/"}]
    assert create_session.site_logged_in(cookies, "instagram") is True


class FakeContext:
    """A logged-in browser context stand-in: storage_state writes a
    fixture storage-state JSON to the requested path."""

    def __init__(self, cookies):
        self._cookies = cookies
        self.saved_paths = []

    def cookies(self):
        return list(self._cookies)

    def storage_state(self, path):
        self.saved_paths.append(path)
        _write_state_file(
            Path(path),
            [{"name": c["name"], "value": c["value"],
              "domain": c["domain"], "path": c.get("path", "/"),
              "expires": -1, "secure": True, "httpOnly": True}
             for c in self._cookies])
        return path


def test_save_storage_state_writes_and_validates(tmp_path):
    ctx = FakeContext([{"name": "sessionid", "value": "fixture",
                        "domain": ".instagram.com", "path": "/"}])
    target = str(tmp_path / "sessions" / "storage_state.json")
    count = create_session.save_storage_state(ctx, target)
    assert count == 1
    assert ctx.saved_paths == [target]
    state = load_session_state(target)
    assert len(state.cookies) == 1
    assert state.cookies[0].name == "sessionid"
    assert state.verify_unchanged() is True


def test_save_storage_state_backs_up_existing_file(tmp_path):
    target = tmp_path / "sessions" / "storage_state.json"
    _write_state_file(target, [{"name": "old", "value": "old",
                                "domain": ".example.com", "path": "/",
                                "expires": -1, "secure": False,
                                "httpOnly": False}])
    ctx = FakeContext([{"name": "sessionid", "value": "new",
                        "domain": ".instagram.com", "path": "/"}])
    create_session.save_storage_state(ctx, str(target))
    backup = target.with_name("storage_state.json.bak")
    assert backup.exists()
    assert json.loads(backup.read_text(encoding="utf-8"))[
        "cookies"][0]["name"] == "old"
    assert load_session_state(str(target)).cookies[0].name == "sessionid"


def test_wait_for_login_true_when_cookie_appears():
    ctx = FakeContext([])

    calls = {"n": 0}

    def cookies():
        calls["n"] += 1
        if calls["n"] >= 3:
            return [{"name": "sessionid", "value": "x",
                     "domain": ".instagram.com", "path": "/"}]
        return []

    ctx.cookies = cookies
    assert create_session.wait_for_login(
        ctx, "instagram", timeout_s=60.0, poll_s=0.01,
        sleep=lambda s: None) is True
    assert calls["n"] == 3


def test_wait_for_login_false_on_timeout():
    ctx = FakeContext([])
    assert create_session.wait_for_login(
        ctx, "instagram", timeout_s=0, poll_s=0.01,
        sleep=lambda s: None) is False


def test_default_data_dir_prefers_env(monkeypatch, tmp_path):
    monkeypatch.setenv("MITTIFIED_DATA", str(tmp_path))
    assert create_session.default_data_dir() == str(tmp_path)
    assert create_session.default_session_path() == str(
        tmp_path / "sessions" / "storage_state.json")


def test_main_rejects_unknown_site():
    assert create_session.main(["--sites", "nope"]) == 2


def test_main_missing_browser_library_returns_3(monkeypatch):
    def _missing():
        raise ImportError("no browser library here")

    monkeypatch.setattr(create_session, "_load_browser_library", _missing)
    assert create_session.main(["--sites", "instagram"]) == 3


def test_main_no_sites_requested_returns_2():
    assert create_session.main(["--sites", " , "]) == 2
