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


# --- Task 11 close-out: the sweep is explicitly cookie-less --------------
# No production fetch path consumes the jar above, because no fetch path
# needs a session: every live adapter is an unauthenticated public
# fetch. These tests prove no Cookie header leaves on any of them, so
# the jar correctly has no consumer — the sweep sends no cookies at all.

def test_no_cookie_header_on_any_urllib_fetch_path(monkeypatch):
    """RSS, FxTwitter and Facebook default openers build plain urllib
    Requests: capture them at urlopen and assert no Cookie header."""
    import urllib.request

    from facebook import _default_opener as fb_opener
    from fxtwitter import FxTwitterAdapter
    from rss import RssAdapter

    captured = []

    class _Resp:
        def __init__(self, body):
            self._body = body

        def read(self):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(req, timeout=30):
        captured.append(req)
        return _Resp(b"<feed></feed>")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    RssAdapter._default_opener("https://www.example.com/feed")
    FxTwitterAdapter._default_opener("https://api.fxtwitter.com/x")
    fb_opener("https://www.facebook.com/duckybhaivlogs")
    assert len(captured) == 3
    for req in captured:
        assert isinstance(req, urllib.request.Request)
        assert req.get_header("Cookie") is None
        assert "Cookie" not in req.headers
        assert "Cookie" not in req.unredirected_hdrs


def test_tiktok_ytdlp_opts_carry_no_auth():
    """The TikTok adapter's yt-dlp options contain no cookiefile,
    username, password or proxy — captured through a fake factory."""
    from tiktok import TikTokAdapter

    seen_opts = []

    class _FakeYDL:
        def __init__(self, opts):
            seen_opts.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download=False):
            return {"entries": []}

    adapter = TikTokAdapter(["somehandle"], ytdlp_factory=_FakeYDL,
                            sleep=lambda s: None, min_interval_s=0)
    assert adapter.poll(None) == []
    assert seen_opts, "yt-dlp factory was never called"
    for opts in seen_opts:
        for banned in ("cookiefile", "cookiesfrombrowser", "username",
                       "password", "proxy", "impersonate"):
            assert banned not in opts


def test_instagram_adapter_uses_no_session(tmp_path):
    """The Instagram adapter's only loader interaction is profile();
    with a fake loader it collects a public post without any session
    or cookie state existing on the adapter."""
    from instagram import InstaloaderAdapter
    from sweep import SweepContext

    class _FakePost:
        shortcode = "abc123"
        date_utc = None
        caption = "hello"
        is_video = False
        likes = 1
        comments = 0

    class _FakeProfile:
        is_private = False

        def get_posts(self):
            return [_FakePost()]

    class _FakeLoader:
        def profile(self, username):
            return _FakeProfile()

    adapter = InstaloaderAdapter(["somehandle"], loader=_FakeLoader(),
                                 sleep=lambda s: None, min_interval_s=0)
    assert not hasattr(adapter, "cookie_jar")
    assert not hasattr(adapter, "cookies")
    ctx = SweepContext(data_dir=str(tmp_path), now="2026-12-01T08:00:00+00:00")
    packets = adapter.poll(ctx)
    assert len(packets) == 1
    assert packets[0].source_url == "https://www.instagram.com/p/abc123/"


def test_sweep_context_cookie_jars_stay_empty(tmp_path):
    """The runner builds its SweepContext without jars, and a full
    sweep run creates no storage-state file anywhere under the data
    dir — the sweep is cookie-less end to end."""
    from sweep import RecordedSampleAdapter, SweepContext, SweepRunner

    assert SweepContext(data_dir=str(tmp_path)).cookie_jars == {}
    runner = SweepRunner(base=str(tmp_path))
    report = runner.run(
        [RecordedSampleAdapter("youtube",
                               os.path.join(FIXTURES,
                                            "sample_packets.jsonl"))],
        now="2026-12-01T08:00:00+00:00")
    assert report.total_packets == 1
    assert list(tmp_path.rglob("storage_state.json")) == []
    assert list(tmp_path.rglob("*cookie*")) == []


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
