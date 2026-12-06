"""TikTok direct collector tests (task 13, yt-dlp adapter).

Fixture data only — no network, no real handles (fake handles
``creator_alpha`` / ``creator_beta``), no real video IDs. The yt-dlp
backend is a fake factory: it records the options dicts the adapter
passes and answers from canned dicts shaped like real yt-dlp output.
"""

import configparser
import json
import os

import pytest

from mittified_monitor.core.models import AssetPacket
from sweep import SweepRunner
from tiktok import (
    DEFAULT_HANDLES,
    TikTokAdapter,
    _system_ca_bundle_path,
    _ytdlp_extra_opts,
    handles_from_config,
    is_login_wall_error,
    video_info_to_packet,
)
import tiktok as tiktok_mod

NOW = "2026-12-06T06:00:00+00:00"

# Canned yt-dlp output shapes (fake handles / ids, real field names).
VIDEO_A = {
    "id": "1111111111111111111",
    "uploader": "creator_alpha",
    "uploader_id": "1000000000000000001",
    "title": "Short title #creatoralpha",
    "description": "Full caption here #creatoralpha #drama",
    "upload_date": "20251201",
    "timestamp": 1764547200,  # 2025-12-01T00:00:00Z
    "webpage_url": "https://www.tiktok.com/@creator_alpha/video/1111111111111111111",
    "like_count": 1200,
    "comment_count": 45,
    "view_count": 98000,
    "duration": 22,
}
VIDEO_B = {
    "id": "2222222222222222222",
    "uploader": "creator_beta",
    "uploader_id": "1000000000000000002",
    "title": "Beta clip",
    "description": "",
    "upload_date": "20251202",
    "timestamp": 1764633600,
    "webpage_url": "https://www.tiktok.com/@creator_beta/video/2222222222222222222",
    "like_count": 300,
    "comment_count": 12,
    "view_count": 15000,
    "duration": 15,
}
LISTING_A = {"entries": [
    {"id": VIDEO_A["id"], "title": VIDEO_A["title"],
     "url": VIDEO_A["webpage_url"]},
    {"id": "3333333333333333333", "title": "Gated clip",
     "url": "https://www.tiktok.com/@creator_alpha/video/3333333333333333333"},
    {"title": "No URL entry"},
]}
LISTING_B = {"entries": [
    {"id": VIDEO_B["id"], "title": VIDEO_B["title"],
     "url": VIDEO_B["webpage_url"]},
]}


class FakeYtDlp:
    """Fake yt-dlp YoutubeDL: answers from a url -> dict-or-exception map."""

    def __init__(self, routes):
        self.routes = routes

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=False):
        route = self.routes.get(url)
        if isinstance(route, Exception):
            raise route
        if route is None:
            raise RuntimeError(f"unexpected url in fake backend: {url}")
        return route


def _make_factory(routes, opts_seen):
    """Factory returning a FakeYtDlp; records every opts dict passed."""
    def factory(opts):
        opts_seen.append(dict(opts))
        return FakeYtDlp(routes)
    return factory


@pytest.fixture(autouse=True)
def _reset_host_clock():
    tiktok_mod._HOST_LAST_FETCH.clear()
    yield
    tiktok_mod._HOST_LAST_FETCH.clear()


# --- packet mapping -------------------------------------------------------

def test_video_info_to_packet_maps_real_fields():
    packet = video_info_to_packet(VIDEO_A, now=NOW)
    assert isinstance(packet, AssetPacket)
    assert packet.packet_id == "tiktok-1111111111111111111"
    assert packet.platform == "tiktok"
    assert packet.kind == "clip"
    assert packet.creator_handle == "@creator_alpha"
    assert packet.source_url == VIDEO_A["webpage_url"]
    assert packet.captured_at == NOW
    # Full caption wins over the title; the video's own upload time is
    # the posted date (fetch date is never a posted date).
    assert packet.text == "Full caption here #creatoralpha #drama"
    assert packet.metrics["published"] == "2025-12-01T00:00:00+00:00"
    assert packet.metrics["view_count"] == 98000
    assert packet.metrics["like_count"] == 1200
    assert packet.metrics["comment_count"] == 45
    assert packet.metrics["duration"] == 22
    assert packet.metrics["uploader_id"] == "1000000000000000001"


def test_video_info_to_packet_falls_back_to_title():
    packet = video_info_to_packet(VIDEO_B, now=NOW)
    assert packet is not None
    assert packet.text == "Beta clip"
    assert packet.metrics["published"] == "2025-12-02T00:00:00+00:00"


def test_video_info_to_packet_rejects_unusable_info():
    assert video_info_to_packet({}, now=NOW) is None
    assert video_info_to_packet(None, now=NOW) is None
    assert video_info_to_packet({"id": "1"}, now=NOW) is None  # no uploader
    assert video_info_to_packet(
        {"uploader": "creator_alpha"}, now=NOW) is None  # no id
    assert video_info_to_packet(
        {"id": "1", "uploader": "creator_alpha"}, now=NOW) is None  # no text
    bad_ts = dict(VIDEO_A, timestamp="not-a-number")
    packet = video_info_to_packet(bad_ts, now=NOW)
    assert packet is not None
    assert packet.metrics["published"] is None


# --- config ---------------------------------------------------------------

def _cfg(text):
    cfg = configparser.ConfigParser()
    cfg.read_string(text)
    return cfg


def test_handles_from_config_parses_and_strips_at():
    cfg = _cfg("[tiktok]\nhandles = @creator_alpha, creator_beta \n")
    assert handles_from_config(cfg) == ["creator_alpha", "creator_beta"]


def test_handles_from_config_falls_back_to_verified_defaults():
    assert handles_from_config(None) == list(DEFAULT_HANDLES)
    assert handles_from_config(_cfg("[tiktok]\nhandles = \n")) == list(
        DEFAULT_HANDLES)
    assert handles_from_config(_cfg("[other]\nx = 1\n")) == list(
        DEFAULT_HANDLES)


def test_default_handles_are_the_verified_ones():
    assert DEFAULT_HANDLES == ("duckybhai", "raajabbutt1")


# --- login-wall detection -------------------------------------------------

def test_is_login_wall_error():
    assert is_login_wall_error(RuntimeError(
        "ERROR: [TikTok] 123: Unable to download webpage: "
        "HTTP Error 403: Forbidden"))
    assert is_login_wall_error(RuntimeError("Login required to view this"))
    assert is_login_wall_error(RuntimeError("msToken expired"))
    assert is_login_wall_error(RuntimeError("please provide cookies"))
    assert not is_login_wall_error(RuntimeError("network timeout"))
    assert not is_login_wall_error(RuntimeError("video unavailable"))


# --- adapter --------------------------------------------------------------

def _routes(listing_exc=None):
    routes = {
        "https://www.tiktok.com/@creator_alpha": listing_exc or LISTING_A,
        "https://www.tiktok.com/@creator_beta": LISTING_B,
        VIDEO_A["webpage_url"]: VIDEO_A,
        VIDEO_B["webpage_url"]: VIDEO_B,
        "https://www.tiktok.com/@creator_alpha/video/3333333333333333333":
            RuntimeError("ERROR: video is private"),
    }
    return routes


def test_poll_collects_packets_and_skips_gated_video():
    opts_seen = []
    adapter = TikTokAdapter(
        handles=["creator_alpha", "creator_beta"],
        per_handle=10,
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    packets = adapter.poll(ctx=None)
    assert [p.packet_id for p in packets] == [
        "tiktok-1111111111111111111", "tiktok-2222222222222222222"]
    assert all(p.platform == "tiktok" for p in packets)
    # Gated video (private) + entry without a URL are skipped, not fatal.
    assert adapter.skipped == 2


def test_poll_passes_no_auth_options_to_ytdlp():
    opts_seen = []
    adapter = TikTokAdapter(
        handles=["creator_alpha"],
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    adapter.poll(ctx=None)
    assert opts_seen, "adapter must call the yt-dlp factory"
    forbidden = {"cookiefile", "cookies", "username", "password",
                 "proxy", "impersonate", "impersonate_target"}
    for opts in opts_seen:
        assert not (set(opts) & forbidden), f"auth option leaked: {opts}"
        assert opts.get("skip_download") is True  # metadata only, no bytes


def test_poll_respects_per_handle_cap_in_listing_opts():
    opts_seen = []
    adapter = TikTokAdapter(
        handles=["creator_alpha"],
        per_handle=3,
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    adapter.poll(ctx=None)
    listing_opts = [o for o in opts_seen if o.get("extract_flat")]
    assert listing_opts and listing_opts[0]["playlistend"] == 3


def test_poll_listing_login_wall_raises_as_blocked():
    opts_seen = []
    adapter = TikTokAdapter(
        handles=["creator_alpha"],
        ytdlp_factory=_make_factory(
            _routes(listing_exc=RuntimeError(
                "Unable to download webpage: HTTP Error 403: Forbidden")),
            opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    with pytest.raises(RuntimeError, match="login wall"):
        adapter.poll(ctx=None)


def test_poll_listing_plain_failure_raises_without_login_wall_claim():
    opts_seen = []
    adapter = TikTokAdapter(
        handles=["creator_alpha"],
        ytdlp_factory=_make_factory(
            _routes(listing_exc=RuntimeError("network timeout")),
            opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    with pytest.raises(RuntimeError, match="listing failed"):
        adapter.poll(ctx=None)


def test_poll_enforces_pacing_between_calls():
    sleeps = []
    opts_seen = []
    adapter = TikTokAdapter(
        handles=["creator_alpha", "creator_beta"],
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=sleeps.append,
        min_interval_s=2.0,
    )
    adapter.poll(ctx=None)
    assert sleeps, "adapter must sleep between tiktok.com requests"
    assert all(s > 0 for s in sleeps)


def test_poll_uses_ctx_now_for_capture_time():
    opts_seen = []

    class Ctx:
        now = NOW

    adapter = TikTokAdapter(
        handles=["creator_beta"],
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    packets = adapter.poll(ctx=Ctx())
    assert packets and packets[0].captured_at == NOW


# --- egress CA / system certs (DEFECT A) ----------------------------------
# yt-dlp's Requests handler trusts certifi ONLY and ignores the env CA
# bundle, so after an egress CA rotation the profile leg fails with
# CERTIFICATE_VERIFY_FAILED while stdlib urllib keeps working. The
# adapter passes yt-dlp's ``no-certifi`` compat option whenever an env
# CA bundle exists, switching yt-dlp to the system default certs.
# Verification is never disabled: no ``nocheckcertificate`` anywhere.

_CA_VARS = ("SSL_CERT_FILE", "CURL_CA_BUNDLE", "REQUESTS_CA_BUNDLE")


def _clear_ca_env(monkeypatch):
    for var in _CA_VARS:
        monkeypatch.delenv(var, raising=False)


def test_system_ca_bundle_path_prefers_ssl_cert_file(tmp_path, monkeypatch):
    _clear_ca_env(monkeypatch)
    first = tmp_path / "first.pem"
    second = tmp_path / "second.pem"
    first.write_text("x")
    second.write_text("x")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(second))
    monkeypatch.setenv("SSL_CERT_FILE", str(first))
    assert _system_ca_bundle_path() == str(first)


def test_system_ca_bundle_path_ignores_missing_file(tmp_path, monkeypatch):
    _clear_ca_env(monkeypatch)
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "no-such.pem"))
    assert _system_ca_bundle_path() is None
    assert _ytdlp_extra_opts() == {}


def test_system_ca_bundle_path_none_without_env(monkeypatch):
    _clear_ca_env(monkeypatch)
    assert _system_ca_bundle_path() is None
    assert _ytdlp_extra_opts() == {}


def test_poll_passes_no_certifi_when_env_ca_bundle_present(
        tmp_path, monkeypatch):
    bundle = tmp_path / "ca-bundle.pem"
    bundle.write_text("x")
    _clear_ca_env(monkeypatch)
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
    opts_seen = []
    adapter = TikTokAdapter(
        handles=["creator_alpha"],
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    adapter.poll(ctx=None)
    assert opts_seen, "adapter must call the yt-dlp factory"
    for opts in opts_seen:
        assert opts.get("compat_opts") == {"no-certifi"}
        assert "nocheckcertificate" not in opts  # verification stays ON


def test_poll_keeps_certifi_default_without_env_ca_bundle(monkeypatch):
    _clear_ca_env(monkeypatch)
    opts_seen = []
    adapter = TikTokAdapter(
        handles=["creator_alpha"],
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    adapter.poll(ctx=None)
    assert opts_seen, "adapter must call the yt-dlp factory"
    for opts in opts_seen:
        assert "compat_opts" not in opts  # Windows behaviour unchanged
        assert "nocheckcertificate" not in opts


# --- runner integration ---------------------------------------------------

def _read_jsonl(base, name):
    path = os.path.join(base, f"{name}.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_runner_stores_tiktok_packets(tmp_path):
    opts_seen = []
    adapter = TikTokAdapter(
        handles=["creator_alpha", "creator_beta"],
        ytdlp_factory=_make_factory(_routes(), opts_seen),
        sleep=lambda s: None,
        min_interval_s=0,
    )
    report = SweepRunner(base=str(tmp_path)).run([adapter], now=NOW)
    assert report.total_packets == 2
    assert report.failed_surfaces == []
    stored = _read_jsonl(str(tmp_path), "packets")
    assert len(stored) == 2
    assert {p["platform"] for p in stored} == {"tiktok"}
    assert all(p["source_url"].startswith("https://www.tiktok.com/")
               for p in stored)
    assert all(p["creator_handle"] and p["captured_at"] for p in stored)
    # Repeat pass dedupes on packet_id (task 18).
    report2 = SweepRunner(base=str(tmp_path)).run([adapter], now=NOW)
    assert report2.total_packets == 0
    assert report2.duplicates == 2
