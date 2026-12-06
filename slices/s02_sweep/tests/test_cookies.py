"""Task 11 tests — read-only cookies. Fixture handles only, no network."""

import hashlib
import json
import os

import pytest

from cookies import ReadOnlyCookieJar, load_storage_state

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def fixture(name):
    return os.path.join(FIXTURES, name)


def test_load_storage_state():
    cookies = load_storage_state(fixture("sample_storage_state.json"))
    assert len(cookies) == 2
    by_name = {c.name: c for c in cookies}
    assert by_name["session_read"].domain == ".example.com"
    assert by_name["prefs"].secure is True
    assert by_name["prefs"].expires == 1893456000


def test_rejects_non_json_cookie_source(tmp_path):
    live_store = tmp_path / "Cookies"  # live browser SQLite store
    live_store.write_bytes(b"SQLite format 3\x00")
    with pytest.raises(ValueError, match="only a Playwright"):
        load_storage_state(str(live_store))


def test_rejects_json_without_cookies_key(tmp_path):
    bad = tmp_path / "state.json"
    bad.write_text(json.dumps({"origins": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="not a Playwright storage_state"):
        load_storage_state(str(bad))


def test_cookies_for_matches_domain_path_and_expiry():
    jar = ReadOnlyCookieJar.load(fixture("sample_storage_state.json"))
    # session cookie matches any path under .example.com
    assert [c.name for c in jar.cookies_for("https://www.example.com/feed")] == [
        "session_read"
    ]
    # prefs is scoped to /watch and secure: plain http must not send it
    assert [c.name for c in jar.cookies_for("http://www.example.com/watch")] == [
        "session_read"
    ]
    matched = jar.cookies_for("https://www.example.com/watch?v=x")
    assert {c.name for c in matched} == {"session_read", "prefs"}
    # prefs expires at 1893456000: one second later it must not match
    assert [c.name for c in jar.cookies_for(
        "https://www.example.com/watch", now=1893456001)] == ["session_read"]


def test_header_for_builds_cookie_header():
    jar = ReadOnlyCookieJar.load(fixture("sample_storage_state.json"))
    header = jar.header_for("https://www.example.com/watch?v=x")
    assert "session_read=fixture-token-alpha" in header
    assert "prefs=lang-en" in header
    assert jar.header_for("https://unrelated.example.org/") == ""


def test_jar_has_no_write_path():
    jar = ReadOnlyCookieJar.load(fixture("sample_storage_state.json"))
    for attr in ("save", "set_cookie", "write", "delete_cookie", "clear"):
        assert not hasattr(jar, attr), f"jar must not expose {attr}"


def test_verify_unchanged_detects_modification(tmp_path):
    src = tmp_path / "state.json"
    src.write_bytes(
        open(fixture("sample_storage_state.json"), "rb").read())
    jar = ReadOnlyCookieJar.load(str(src))
    assert jar.verify_unchanged() is True
    with open(src, "ab") as f:
        f.write(b" ")
    assert jar.verify_unchanged() is False


def test_source_file_hash_unchanged_after_use(tmp_path):
    src = tmp_path / "state.json"
    src.write_bytes(
        open(fixture("sample_storage_state.json"), "rb").read())
    before = hashlib.sha256(src.read_bytes()).hexdigest()
    jar = ReadOnlyCookieJar.load(str(src))
    jar.cookies_for("https://www.example.com/feed")
    jar.header_for("https://www.example.com/watch")
    assert hashlib.sha256(src.read_bytes()).hexdigest() == before
    assert jar.verify_unchanged() is True
