"""Tests for slices/s02_sweep/facebook.py — fixtures only, no network.

The fixture (fixtures/facebook_sample.html) is a synthetic public-page
HTML document holding a Relay ``timeline_list_feed_units`` blob with
two fake posts for fake page ``page_alpha``. No real handles, no real
post text, no network anywhere in this file.
"""

import configparser
import json
import os

import pytest

from facebook import (
    DEFAULT_PAGES,
    FacebookAdapter,
    FacebookBlockedError,
    extract_posts,
    find_timeline_json,
    is_login_wall_html,
    normalize_page,
    page_url,
    pages_from_config,
    post_to_packet,
)
import facebook as facebook_mod
from sweep import SweepRunner

FIXTURE_DIR = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "fixtures")
NOW = "2026-12-06T06:00:00+00:00"


def _fixture_html() -> str:
    with open(os.path.join(FIXTURE_DIR, "facebook_sample.html"),
              encoding="utf-8") as f:
        return f.read()


def _cfg(text: str) -> configparser.ConfigParser:
    cfg = configparser.ConfigParser()
    cfg.read_string(text)
    return cfg


@pytest.fixture(autouse=True)
def _reset_host_clock():
    facebook_mod._HOST_LAST_FETCH.clear()
    yield
    facebook_mod._HOST_LAST_FETCH.clear()


# --- page names / config ---------------------------------------------------

def test_normalize_page_variants():
    assert normalize_page("page_alpha") == "page_alpha"
    assert normalize_page("@page_alpha") == "page_alpha"
    assert normalize_page("https://www.facebook.com/page_alpha") == "page_alpha"
    assert normalize_page("https://www.facebook.com/page_alpha/posts/pfbid0XYZ") == "page_alpha"
    assert normalize_page("web.facebook.com/page_alpha?x=1") == "page_alpha"
    assert normalize_page("") == ""
    assert normalize_page("   ") == ""


def test_page_url():
    assert page_url("page_alpha") == "https://www.facebook.com/page_alpha"


def test_pages_from_config_custom_and_fallback():
    cfg = _cfg("[facebook]\npages = page_alpha, @page_beta \n")
    assert pages_from_config(cfg) == ["page_alpha", "page_beta"]
    assert pages_from_config(_cfg("[facebook]\npages = \n")) == list(DEFAULT_PAGES)
    assert pages_from_config(None) == list(DEFAULT_PAGES)
    assert pages_from_config(_cfg("[other]\nx = 1\n")) == list(DEFAULT_PAGES)


def test_default_pages_are_verified_public_pages():
    # Only pages verified live 2026-12-06 (see facebook.py header).
    assert list(DEFAULT_PAGES) == [
        "duckybhaivlogs", "ThePakistanConnect", "RajabButt.pk"]


# --- timeline JSON parsing -------------------------------------------------

def test_find_timeline_json_finds_blob():
    blob = find_timeline_json(_fixture_html())
    assert blob is not None
    assert "require" in blob


def test_find_timeline_json_missing_returns_none():
    assert find_timeline_json("<html><body>no scripts</body></html>") is None
    assert find_timeline_json("") is None


def test_find_timeline_json_skips_broken_json():
    html = ('<script type="application/json">{broken timeline_list_feed_units'
            '</script>')
    assert find_timeline_json(html) is None


def test_extract_posts_fields_and_counts():
    posts = extract_posts(find_timeline_json(_fixture_html()))
    assert len(posts) == 2
    post, reel = posts
    assert post["id"] == "1111111111111111"
    assert post["url"] == ("https://www.facebook.com/page_alpha/posts/"
                           "pfbid0FAKEPOSTAAAAAAAAAAAA")
    assert post["creation_time"] == 1796000000
    assert post["text"] == ("Fake fixture post about creator_alpha "
                            "and creator_beta.")
    assert post["reaction_count"] == 42
    assert post["comment_count"] == 7
    assert post["share_count"] == 3
    assert post["media_count"] == 0
    assert reel["url"] == "https://www.facebook.com/reel/2222222222222222/"
    assert reel["media_count"] == 1


def test_extract_posts_bad_shape_raises():
    with pytest.raises((ValueError, KeyError, TypeError, IndexError)):
        extract_posts({})


# --- packet building --------------------------------------------------------

def test_post_to_packet_fields():
    posts = extract_posts(find_timeline_json(_fixture_html()))
    packet = post_to_packet(posts[0], "page_alpha", now=NOW)
    assert packet.packet_id == "fb-1111111111111111"
    assert packet.platform == "facebook"
    assert packet.kind == "post"
    assert packet.creator_handle == "page_alpha"
    assert packet.captured_at == NOW
    assert packet.text.startswith("Fake fixture post")
    assert packet.metrics["published"] == "2026-11-30T00:53:20+00:00"
    assert packet.metrics["reaction_count"] == 42
    assert packet.metrics["comment_count"] == 7
    assert packet.metrics["share_count"] == 3
    reel = post_to_packet(posts[1], "page_alpha", now=NOW)
    assert reel.kind == "reel"
    assert reel.packet_id == "fb-2222222222222222"


def test_post_to_packet_rejects_unusable():
    assert post_to_packet({"id": "", "url": "https://x", "text": "t"},
                          "page_alpha") is None
    assert post_to_packet({"id": "1", "url": "", "text": "t"},
                          "page_alpha") is None
    assert post_to_packet({"id": "1", "url": "https://x", "text": "  "},
                          "page_alpha") is None
    assert post_to_packet(None, "page_alpha") is None
    assert post_to_packet({"id": "1", "url": "https://x", "text": "t",
                           "creation_time": "not-a-timestamp"},
                          "page_alpha").metrics["published"] is None


# --- login-wall detection ---------------------------------------------------

def test_is_login_wall_html():
    assert is_login_wall_html("Please, you must log in to continue")
    assert is_login_wall_html("Log into Facebook to continue")
    assert is_login_wall_html("your account was temporarily blocked")
    assert not is_login_wall_html("normal public page html")
    assert not is_login_wall_html("")
    # A normal public Page's scripts contain the JS route
    # "/checkpoint/block/" and the word "login" dozens of times —
    # neither is a wall (live false positive, 2026-12-06).
    assert not is_login_wall_html(
        '"/checkpoint/block/":1,"login":1,"LogInButton":1')


# --- adapter poll (fake opener, offline) ------------------------------------

def _opener(routes):
    def open_url(url):
        if url not in routes:
            raise AssertionError(f"unexpected fetch: {url}")
        value = routes[url]
        if isinstance(value, Exception):
            raise value
        return value
    return open_url


class _Ctx:
    now = NOW


def test_poll_returns_fixture_packets_and_records_failed_page():
    adapter = FacebookAdapter(
        pages=["page_alpha", "page_beta"],
        opener=_opener({
            "https://www.facebook.com/page_alpha": _fixture_html(),
            "https://www.facebook.com/page_beta": "<html>no timeline here</html>",
        }),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    packets = adapter.poll(ctx=_Ctx())
    assert len(packets) == 2
    assert {p.packet_id for p in packets} == {
        "fb-1111111111111111", "fb-2222222222222222"}
    assert all(p.platform == "facebook" for p in packets)
    assert all(p.captured_at == NOW for p in packets)
    assert adapter.failed_pages == ["page_beta"]


def test_poll_all_pages_fail_raises_blocked():
    adapter = FacebookAdapter(
        pages=["page_alpha", "page_beta"],
        opener=_opener({
            "https://www.facebook.com/page_alpha": "<html>empty</html>",
            "https://www.facebook.com/page_beta": "<html>empty</html>",
        }),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    with pytest.raises(FacebookBlockedError, match="all pages failed"):
        adapter.poll(ctx=_Ctx())


def test_poll_login_wall_page_counts_as_failed_then_raises():
    adapter = FacebookAdapter(
        pages=["page_alpha"],
        opener=_opener({
            "https://www.facebook.com/page_alpha":
                "<html>You must log in to continue</html>",
        }),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    with pytest.raises(FacebookBlockedError):
        adapter.poll(ctx=_Ctx())
    assert adapter.failed_pages == ["page_alpha"]


def test_poll_uses_ctx_now_for_capture_time():
    adapter = FacebookAdapter(
        pages=["page_alpha"],
        opener=_opener({
            "https://www.facebook.com/page_alpha": _fixture_html(),
        }),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    packets = adapter.poll(ctx=_Ctx())
    assert packets and packets[0].captured_at == NOW


def test_poll_pacing_enforces_min_interval():
    sleeps = []
    adapter = FacebookAdapter(
        pages=["page_alpha", "page_beta"],
        opener=_opener({
            "https://www.facebook.com/page_alpha": _fixture_html(),
            "https://www.facebook.com/page_beta": _fixture_html(),
        }),
        sleep=sleeps.append,
        min_interval_s=2.0,
    )
    adapter.poll(ctx=_Ctx())
    assert sleeps, "adapter must sleep between facebook.com requests"
    assert all(s > 0 for s in sleeps)


# --- runner integration -----------------------------------------------------

def _read_jsonl(base, name):
    path = os.path.join(base, f"{name}.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_runner_stores_facebook_packets(tmp_path):
    adapter = FacebookAdapter(
        pages=["page_alpha"],
        opener=_opener({
            "https://www.facebook.com/page_alpha": _fixture_html(),
        }),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    report = SweepRunner(base=str(tmp_path)).run([adapter], now=NOW)
    assert report.total_packets == 2
    assert report.failed_surfaces == []
    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 2
    assert {p["platform"] for p in stored} == {"facebook"}
    assert all(p["source_url"].startswith("https://www.facebook.com/")
               for p in stored)
    assert all(p["creator_handle"] and p["captured_at"] for p in stored)
    # Repeat pass dedupes on packet_id (task 18).
    report2 = SweepRunner(base=str(tmp_path)).run([adapter], now=NOW)
    assert report2.total_packets == 0
    assert report2.duplicates == 2
