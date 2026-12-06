"""X (Twitter) adapter via the FxEmbed public embed API (task 13 support).

Reads real public X posts with stdlib ``urllib`` only — no paid API key,
no login, no cookies, no session, no guest token, no stealth, no proxy.

Why this route, and why the others were excluded (verified live
2026-12-06, see slices/s02_sweep/README.md "X wiring"):
- snscrape (GPL-3.0, last commit 2023-11-15): DEAD. It needs X's
  logged-out guest-token search endpoints, which X removed; on Python
  3.12 the PyPI release crashes on import (``AttributeError:
  'FileFinder' object has no attribute 'find_module'``), and on 3.11 X
  answers 404 to every search request. Reproduced live in this VM.
- twikit / twifork (MIT) and twscrape (MIT, active): need a LOGGED-IN
  X account (cookies) — excluded by the standing no-login boundary.
  twifork's own README states its GuestClient cannot work: logged-out
  requests get only a ~34 KB page shell and ``activate()`` raises
  ``InvalidSession``.
- Nitter (AGPL-3.0): repository ARCHIVED 2026-09-11; no working public
  instance exists (independent Dec 2026 test: 7 instances, none working).
- Official X API: pay-per-use since Feb 2026 ($0.005 per post read),
  no free tier for new developers — excluded by the $0 rule.
- x.com search direct: HTTP 307 to the login wall (verified live).
- X syndication endpoint (cdn.syndication.twimg.com/tweet-result):
  HTTP 200 but an EMPTY ``{}`` body for a known live tweet — dead.
- FxTwitter search endpoint: HTTP 503, "X/Twitter search is
  unavailable due to current API limitations" — keyword search is NOT
  available. Discovery is therefore handle-timeline based: known public
  handles are polled, which is exactly the monitor's handle model.

What is wired here:
- ``GET https://api.fxtwitter.com/2/profile/{handle}/statuses`` — the
  handle's public timeline (v2 envelope: ``results[]`` with ``id``,
  ``text``, ``url``, ``created_at`` / ``created_timestamp``, ``author``,
  ``likes`` / ``reposts`` / ``replies`` / ``views``). Verified live
  2026-12-06: ``duckybhai`` -> 20 results (18 by @duckybhai, newest
  2026-03-21), ``AroobJatoi`` -> 20 results (newest 2026-12-02),
  ``rajabbutt94`` -> 1 result (2024-05-23, dormant account).
- ``resolve_status(handle, status_id)`` — single-post resolution via
  the v1 envelope (``GET https://api.fxtwitter.com/{handle}/status/
  {id}``). Verified live: Aroob Jatoi's 2025-05-30 post
  (id 1928387303514255371) returns its full verbatim text.

Upstream: FixTweet/FxTwitter, now FxEmbed/FxEmbed on GitHub
(https://github.com/FixTweet/FxTwitter -> FxEmbed/FxEmbed), MIT
license, 6,057 stars, 4,571 commits, current commit b8c476ed (read
2026-12-06), not archived. The code here does NOT vendor the repo: it
is a plain-urllib client of the project's public, documented, no-auth
JSON API (https://api.fxtwitter.com, documented limit 1,000 req/min/
IP, a non-empty User-Agent is required). Only public posts from public
accounts are read; protected/private content is never requested.

Dependency risk, stated plainly: FxTwitter is a third-party proxy of
X data. It can break, rate-limit, or go stale at any time, and it
offers no keyword search. The adapter fails loud on 429/5xx (the
sweep runner marks the surface failed — circuit-breaker semantics,
task 9) and skips a handle on 404 (suspended/renamed/deleted) while
recording the reason in ``last_errors`` instead of failing the sweep.
Observed live 2026-12-06: the public instance is FLAKY per request —
``duckybhai`` returned HTTP 200 with 20 results, then HTTP 404 on the
next sweep minutes later, then HTTP 200 with 19 results again. A 404
is therefore treated as "handle unavailable this pass", not "handle
gone forever": the next sweep cycle retries it, and the dedupe in
``SweepRunner`` means a recovered handle only stores its new packets.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from mittified_monitor.core.models import AssetPacket, utcnow

API_BASE = "https://api.fxtwitter.com"
USER_AGENT = "MittifiedMonitor/1.0 (public embed reader)"

# Shared per-host last-fetch clock (same pattern as rss.py): several
# handles share api.fxtwitter.com, so instance pacing alone would let
# them fire back-to-back, breaking the SOP >= 2s per-host rule.
_HOST_LAST_FETCH: dict[str, float] = {}

# "Sat Mar 21 18:52:27 +0000 2026" -> ISO-8601 UTC.
_CREATED_AT_FMT = "%a %b %d %H:%M:%S %z %Y"


def _iso_created_at(result: dict) -> str:
    """Best posted timestamp for one FxTwitter result, ISO-8601 UTC."""
    raw = (result.get("created_at") or "").strip()
    if raw:
        try:
            return datetime.strptime(raw, _CREATED_AT_FMT).astimezone(
                timezone.utc).isoformat(timespec="seconds")
        except ValueError:
            pass
    ts = result.get("created_timestamp")
    if isinstance(ts, (int, float)) and ts > 0:
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(
            timespec="seconds")
    return ""


def _packet_id(status_id: str) -> str:
    """Stable id: sha256 (builtin hash() is salted per process)."""
    digest = hashlib.sha256(f"x|{status_id}".encode("utf-8")).hexdigest()
    return f"x-{int(digest[:12], 16) % 10**10:010d}"


def _result_to_packet(result: dict, timeline_handle: str,
                     now: str) -> AssetPacket | None:
    """One FxTwitter v2 result -> AssetPacket (None when unusable)."""
    status_id = str(result.get("id") or "").strip()
    text = (result.get("text") or "").strip()
    url = (result.get("url") or "").strip()
    author = result.get("author") or {}
    handle = str(author.get("screen_name") or "").strip()
    if not status_id or not text or not url or not handle:
        return None
    published = _iso_created_at(result)
    metrics: dict = {
        "published": published,
        "timeline_handle": timeline_handle,
        "api": "fxtwitter",
    }
    for key in ("likes", "reposts", "replies", "views"):
        value = result.get(key)
        if isinstance(value, (int, float)):
            metrics[key] = value
    return AssetPacket(
        packet_id=_packet_id(status_id),
        source_url=url,
        captured_at=now,
        creator_handle=handle,
        platform="x",
        kind="post",
        text=text,
        metrics=metrics,
    )


def _status_envelope_to_packet(envelope: dict, now: str) -> AssetPacket | None:
    """One FxTwitter v1 single-status envelope -> AssetPacket.

    The v1 ``/2/status/{id}`` route returns ``{"tweet": {...}}`` and the
    legacy ``/{handle}/status/{id}`` route returns the same shape; the
    inner tweet carries the same fields ``_result_to_packet`` reads.
    """
    tweet = envelope.get("tweet") or {}
    if not tweet:
        return None
    packet = _result_to_packet(tweet, timeline_handle="", now=now)
    if packet is not None:
        packet.metrics["timeline_handle"] = ""
    return packet


class FxTwitterAdapter:
    """Poll public X timelines for a list of known handles.

    ``surface`` is ``"x"`` (already listed in sweep.py SURFACES and in
    config.ini [sweep] surfaces). Handles are constructor arguments so
    the live sweep passes verified handles explicitly; a future
    ``[x] handles = ...`` config key can feed them without touching
    this module. The opener and sleep are injectable so tests run
    entirely offline against fixture bytes.
    """

    surface = "x"

    def __init__(self, handles: list[str], opener=None, sleep=None,
                 min_interval_s: float = 2.0):
        self.handles = [h.strip().lstrip("@") for h in handles if h.strip()]
        self._opener = opener or self._default_opener
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        self._last_fetch = 0.0
        # Per-handle failure notes from the last poll (404 skips, etc.),
        # for the sweep report — never raised, never stored as packets.
        self.last_errors: list[str] = []

    @staticmethod
    def _default_opener(url: str) -> bytes:
        req = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT,
        })
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read()

    def _pace(self) -> None:
        now = time.monotonic()
        host = urllib.parse.urlparse(API_BASE).netloc
        wait = 0.0
        elapsed = now - self._last_fetch
        if elapsed < self._min_interval_s:
            wait = max(wait, self._min_interval_s - elapsed)
        host_elapsed = now - _HOST_LAST_FETCH.get(host, 0.0)
        if host_elapsed < self._min_interval_s:
            wait = max(wait, self._min_interval_s - host_elapsed)
        if wait > 0:
            self._sleep(wait)
        self._last_fetch = time.monotonic()
        _HOST_LAST_FETCH[host] = self._last_fetch

    def _fetch_json(self, url: str) -> dict:
        """GET + parse JSON. 404 -> {} (handle gone); 429/5xx -> raise."""
        self._pace()
        try:
            raw = self._opener(url)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return {}
            # 429 / 403 / 5xx: fail loud so the sweep runner marks the
            # surface failed (circuit breaker, task 9) instead of
            # silently returning an empty timeline.
            raise RuntimeError(
                f"FxTwitter {exc.code} on {url}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"FxTwitter fetch failed for {url}: "
                               f"{exc}") from exc
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def fetch_handle(self, handle: str, now: str | None = None) -> list[AssetPacket]:
        """One handle's public timeline -> packets (empty when gone/empty)."""
        now = now or utcnow()
        url = f"{API_BASE}/2/profile/{handle}/statuses"
        data = self._fetch_json(url)
        if not data:
            self.last_errors.append(
                f"{handle}: 404 (handle missing/suspended/renamed)")
            return []
        if data.get("code") not in (200, None):
            # e.g. code 503: upstream search/timeline unavailable.
            self.last_errors.append(
                f"{handle}: api code {data.get('code')}: "
                f"{data.get('message', '')}")
            return []
        packets = []
        for result in data.get("results") or []:
            if not isinstance(result, dict):
                continue
            packet = _result_to_packet(result, timeline_handle=handle,
                                       now=now)
            if packet is not None:
                packets.append(packet)
        return packets

    def poll(self, ctx) -> list[AssetPacket]:
        """SurfaceAdapter protocol: all handles, in order, paced."""
        now = ctx.now or utcnow()
        self.last_errors = []
        packets: list[AssetPacket] = []
        for handle in self.handles:
            packets.extend(self.fetch_handle(handle, now=now))
        return packets


def resolve_status(handle: str, status_id: str, opener=None,
                   sleep=None, now: str | None = None) -> AssetPacket | None:
    """Resolve ONE public post by handle + id via the v1 endpoint.

    Used to resolve a post whose URL/ID is already known (e.g. embedded
    in a news article). Returns None when the post is gone/private.
    No login, no session — plain GET on the public embed API.
    """
    now = now or utcnow()
    adapter = FxTwitterAdapter([], opener=opener, sleep=sleep,
                               min_interval_s=0)
    url = f"{API_BASE}/{handle}/status/{status_id}"
    try:
        data = adapter._fetch_json(url)
    except RuntimeError:
        return None
    if not data or data.get("code") not in (200, None):
        return None
    return _status_envelope_to_packet(data, now=now)
