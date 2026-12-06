"""Session plumbing tests — fixture storage-state files only.

No real accounts, no real cookies, no network, no Playwright install
needed: the browser is always a fake factory. The one test that needs
the REAL missing-Playwright behaviour (PlaywrightNotInstalledError)
relies on Playwright not being installed in this venv, which is the
project's deliberate state (requirements.txt, 2026-12-06).
"""

import hashlib
import json
import os

import pytest

from sessions import (
    PlaywrightNotInstalledError,
    SessionBrowser,
    SessionFileError,
    SessionHaltError,
    SessionState,
    apply_session_cookies_to_loader,
    default_session_path,
    is_captcha_html,
    is_halt_exception,
    is_rate_limited_status,
    load_session_state,
    resolve_session_path,
    session_state_from_config,
)

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _exc(name, message=""):
    return type(name, (Exception,), {})(message or name)


def _write_fixture_state(tmp_path, name="storage_state.json"):
    """Fake Playwright storage state (fake cookie values only)."""
    path = tmp_path / name
    path.write_text(json.dumps({
        "cookies": [
            {"name": "sessionid", "value": "fixture-sessionid",
             "domain": ".instagram.com", "path": "/",
             "expires": -1, "secure": True, "httpOnly": True},
            {"name": "c_user", "value": "fixture-c-user",
             "domain": ".facebook.com", "path": "/",
             "expires": -1, "secure": True, "httpOnly": True},
        ],
        "origins": [],
    }), encoding="utf-8")
    return str(path)


class FakeConfig:
    def __init__(self, mapping):
        self._mapping = mapping

    def get(self, section, key, fallback=""):
        return self._mapping.get((section, key), fallback)


# --- path resolution ---------------------------------------------------

def test_default_session_path_is_isolated_sessions_subfolder(tmp_path):
    assert default_session_path(str(tmp_path)) == str(
        tmp_path / "sessions" / "storage_state.json")


def test_resolve_returns_none_when_no_file_exists(tmp_path):
    assert resolve_session_path(None, str(tmp_path)) is None
    assert resolve_session_path(
        FakeConfig({}), str(tmp_path)) is None


def test_resolve_config_absolute_path_wins(tmp_path):
    path = _write_fixture_state(tmp_path)
    cfg = FakeConfig({("sessions", "storage_state"): path})
    assert resolve_session_path(cfg, str(tmp_path)) == path


def test_resolve_config_relative_path_joins_data_dir(tmp_path):
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    _write_fixture_state(sessions_dir)
    cfg = FakeConfig({("sessions", "storage_state"):
                      "sessions/storage_state.json"})
    assert resolve_session_path(cfg, str(tmp_path)) == str(
        sessions_dir / "storage_state.json")


def test_resolve_configured_but_missing_file_is_anonymous(tmp_path):
    cfg = FakeConfig({("sessions", "storage_state"):
                      "/no/such/storage_state.json"})
    assert resolve_session_path(cfg, str(tmp_path)) is None


# --- loading + read-only guarantees ------------------------------------

def test_load_fixture_state_parses_cookies():
    state = load_session_state(
        os.path.join(FIXTURES, "sample_storage_state.json"))
    assert [c.name for c in state.cookies] == ["session_read", "prefs"]
    assert state.path.endswith("sample_storage_state.json")


def test_load_state_verify_unchanged_and_tamper(tmp_path):
    path = _write_fixture_state(tmp_path)
    state = load_session_state(path)
    assert state.verify_unchanged() is True
    with open(path, "a", encoding="utf-8") as f:
        f.write(" ")
    assert state.verify_unchanged() is False


def test_load_state_rejects_bad_json(tmp_path):
    bad = tmp_path / "storage_state.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(SessionFileError):
        load_session_state(str(bad))


def test_load_state_rejects_missing_cookies_key(tmp_path):
    bad = tmp_path / "storage_state.json"
    bad.write_text(json.dumps({"origins": []}), encoding="utf-8")
    with pytest.raises(SessionFileError):
        load_session_state(str(bad))


def test_load_state_rejects_non_json_extension(tmp_path):
    store = tmp_path / "Cookies"
    store.write_bytes(b"SQLite format 3\x00")
    with pytest.raises(SessionFileError):
        load_session_state(str(store))


def test_load_missing_file_raises_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_session_state(str(tmp_path / "storage_state.json"))


def test_session_state_has_no_write_path_and_file_bytes_unchanged(tmp_path):
    path = _write_fixture_state(tmp_path)
    before = hashlib.sha256(open(path, "rb").read()).hexdigest()
    state = load_session_state(path)
    assert not hasattr(state, "save")
    assert not hasattr(state, "set_cookie")
    assert not hasattr(state, "clear")
    _ = state.cookie_header_for("https://www.instagram.com/")
    assert state.verify_unchanged() is True
    assert hashlib.sha256(open(path, "rb").read()).hexdigest() == before


def test_cookies_for_domain_matches_parent_domain(tmp_path):
    state = load_session_state(_write_fixture_state(tmp_path))
    assert [c.name for c in state.cookies_for_domain("instagram.com")] == \
        ["sessionid"]
    assert [c.name for c in
            state.cookies_for_domain("www.instagram.com")] == ["sessionid"]
    assert state.cookies_for_domain("example.com") == []


def test_session_state_from_config_loads_when_present(tmp_path):
    path = _write_fixture_state(tmp_path)
    cfg = FakeConfig({("sessions", "storage_state"): path})
    state = session_state_from_config(cfg, str(tmp_path))
    assert isinstance(state, SessionState)
    assert state.path == path


def test_session_state_from_config_none_when_absent(tmp_path):
    assert session_state_from_config(FakeConfig({}),
                                     str(tmp_path)) is None


# --- halt detection ------------------------------------------------------

def test_captcha_markers_detected():
    assert is_captcha_html("<html>Please complete a captcha</html>")
    assert is_captcha_html("<html>Verify you're human to continue</html>")
    assert is_captcha_html("<html>Are you a robot?</html>")
    assert is_captcha_html("<html>unusual traffic from your network</html>")


def test_captcha_detection_ignores_bare_checkpoint_and_login_words():
    # The facebook.py lesson: normal public Page HTML contains the
    # "/checkpoint/block/" JS route and "login" dozens of times —
    # bare words must NOT halt a healthy fetch.
    html = ('<html><script src="/checkpoint/block/"></script>'
            '<a href="/login/">login</a> challenge-response.js</html>')
    assert is_captcha_html(html) is False
    assert is_captcha_html("<html>normal page, nothing here</html>") \
        is False


def test_rate_limited_status_only_429():
    assert is_rate_limited_status(429) is True
    assert is_rate_limited_status("429") is True
    assert is_rate_limited_status(200) is False
    assert is_rate_limited_status(403) is False
    assert is_rate_limited_status(None) is False


def test_is_halt_exception():
    assert is_halt_exception(
        _exc("TooManyRequestsException", "429 Too Many Requests"))
    assert is_halt_exception(Exception("HTTP 429 from instagram"))
    assert is_halt_exception(Exception("captcha challenge required"))
    assert is_halt_exception(Exception("rate limit exceeded"))
    assert is_halt_exception(_exc("LoginRequiredException",
                                   "Login required.")) is False
    assert is_halt_exception(ValueError("plain failure")) is False


# --- session browser (fake Playwright) -----------------------------------

class FakeResponse:
    def __init__(self, status=200):
        self.status = status


class FakePage:
    def __init__(self, html, status=200):
        self._html = html
        self._status = status
        self.goto_calls: list[str] = []
        self.closed = False

    def goto(self, url, wait_until=None, timeout=None):
        self.goto_calls.append(url)
        return FakeResponse(self._status)

    def content(self):
        return self._html

    def close(self):
        self.closed = True


class FakeContext:
    def __init__(self, page):
        self._page = page
        self.kwargs: dict = {}
        self.closed = False

    def new_page(self):
        return self._page

    def close(self):
        self.closed = True


class FakeBrowser:
    def __init__(self, page):
        self._page = page
        self.contexts: list[FakeContext] = []
        self.closed = False

    def new_context(self, **kwargs):
        ctx = FakeContext(self._page)
        ctx.kwargs = dict(kwargs)
        self.contexts.append(ctx)
        return ctx

    def close(self):
        self.closed = True


def _session_browser(tmp_path, html="<html>ok</html>", status=200,
                     session=True):
    page = FakePage(html, status=status)
    browser = FakeBrowser(page)
    state = (load_session_state(_write_fixture_state(tmp_path))
             if session else None)
    sb = SessionBrowser(state, browser_factory=lambda: browser)
    return sb, browser, page


def test_browser_fetch_returns_html_and_passes_storage_state(tmp_path):
    sb, browser, page = _session_browser(tmp_path)
    html = sb.fetch("https://www.facebook.com/duckybhaivlogs")
    assert html == "<html>ok</html>"
    assert sb.fetch_count == 1
    assert sb.session_mode == "session"
    assert page.goto_calls == ["https://www.facebook.com/duckybhaivlogs"]
    assert browser.contexts[0].kwargs["storage_state"].endswith(
        "storage_state.json")
    assert sb.verify_unchanged() is True


def test_browser_anonymous_context_has_no_storage_state(tmp_path):
    sb, browser, page = _session_browser(tmp_path, session=False)
    assert sb.fetch("https://example.com") == "<html>ok</html>"
    assert sb.session_mode == "anonymous"
    assert browser.contexts[0].kwargs == {}


def test_browser_halt_on_429_no_retry(tmp_path):
    sb, browser, page = _session_browser(tmp_path, status=429)
    with pytest.raises(SessionHaltError, match="429"):
        sb.fetch("https://www.instagram.com/stories/x/")
    assert sb.halted is True
    assert "429" in sb.halt_reason
    assert browser.contexts[0].closed is True
    # Second fetch raises again without touching the network.
    with pytest.raises(SessionHaltError):
        sb.fetch("https://www.instagram.com/stories/x/")
    assert len(page.goto_calls) == 1
    assert sb.fetch_count == 0


def test_browser_halt_on_captcha_html_no_retry(tmp_path):
    sb, browser, page = _session_browser(
        tmp_path, html="<html>Verify you're human</html>")
    with pytest.raises(SessionHaltError, match="captcha"):
        sb.fetch("https://www.facebook.com/duckybhaivlogs")
    assert sb.halted is True
    assert browser.contexts[0].closed is True
    with pytest.raises(SessionHaltError):
        sb.fetch("https://www.facebook.com/duckybhaivlogs")
    assert len(page.goto_calls) == 1


def test_browser_missing_playwright_raises_named_error(tmp_path):
    # No fake factory: the lazy import must fail loudly (Playwright
    # is deliberately not installed) — never silently anonymous.
    state = load_session_state(_write_fixture_state(tmp_path))
    sb = SessionBrowser(state)
    with pytest.raises(PlaywrightNotInstalledError,
                       match="pip install playwright"):
        sb.fetch("https://www.facebook.com/duckybhaivlogs")


# --- instaloader cookie transfer -----------------------------------------

class FakeJar:
    def __init__(self):
        self.set_calls: list[tuple] = []

    def set(self, name, value, domain="", path="/"):
        self.set_calls.append((name, value, domain, path))


class FakeLoaderWithJar:
    def __init__(self):
        self.context = type("Ctx", (), {})()
        self.context._session = type("Sess", (), {})()
        self.context._session.cookies = FakeJar()


def test_apply_session_cookies_sets_jar_and_counts(tmp_path):
    state = load_session_state(_write_fixture_state(tmp_path))
    loader = FakeLoaderWithJar()
    assert apply_session_cookies_to_loader(loader, state) == 2
    assert loader.context._session.cookies.set_calls == [
        ("sessionid", "fixture-sessionid", ".instagram.com", "/"),
        ("c_user", "fixture-c-user", ".facebook.com", "/"),
    ]


def test_apply_session_cookies_requires_a_jar(tmp_path):
    state = load_session_state(_write_fixture_state(tmp_path))
    with pytest.raises(SessionFileError, match="no cookie jar"):
        apply_session_cookies_to_loader(object(), state)


def test_load_session_state_reads_username(tmp_path):
    """Top-level 'username' in the file is the session's account.

    The IG stories loader needs it: instaloader counts a session as
    logged in only when context.username is set (2026-12-06 bug —
    cookies alone left get_stories blocked before any request).
    """
    path = tmp_path / "storage_state.json"
    path.write_text(json.dumps({
        "username": "fixture-handle",
        "cookies": [
            {"name": "sessionid", "value": "fixture-sessionid",
             "domain": ".instagram.com", "path": "/",
             "expires": -1, "secure": True, "httpOnly": True},
        ],
        "origins": [],
    }), encoding="utf-8")
    assert load_session_state(str(path)).username == "fixture-handle"


def test_load_session_state_username_defaults_to_none(tmp_path):
    assert load_session_state(_write_fixture_state(tmp_path)).username is None
