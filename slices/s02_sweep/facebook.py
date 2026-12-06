"""Facebook public-page collector (task 13) — GITHUB-FIRST adoption,
vendored technique, stdlib only.

Technique adopted from SSujitX/facebook-pages-scraper
(https://github.com/SSujitX/facebook-pages-scraper, MIT, PyPI 0.0.5
released 2026-09-29, commit d6278d52b17967f1a234115059f3de7292513165,
70 stars / 93 commits): fetch a public Page's HTML and read the
``timeline_list_feed_units`` JSON Facebook itself embeds in a
``<script type="application/json">`` blob. The first HTML document
carries only the page's latest timeline post, so one sweep pass yields
at most one packet per page — thin, but real.

What this adapter does NOT do (hard boundaries, unchanged):
- The upstream package is NOT a dependency here, for two reasons
  found live 2026-12-06. (1) It is broken out of the box: it imports
  ``selectolax.parser`` (Modest backend), which selectolax 1.0 removed
  — a plain install fails at import with ``ImportError: Modest backend
  is deprecated``; it only runs after pinning ``selectolax<1.0``.
  (2) It fetches through ``curl_cffi.Session(impersonate="chrome")`` —
  TLS-fingerprint impersonation of a real Chrome browser. That is
  anti-detect/stealth by function: a plain request gets HTTP 400 from
  facebook.com, the impersonated one gets through. A tool that needs
  stealth to work is EXCLUDED by the task boundary, so the package
  itself is NOT wired. Only its (MIT-licensed) parse logic is vendored
  below, re-implemented with stdlib ``urllib`` + ``json`` + ``re`` and
  an honest header set (a normal browser User-Agent string plus the
  standard Accept / Sec-Fetch headers — no TLS impersonation, no
  cookies, no session, no proxy, no login). Proven live 2026-12-06:
  the same public pages return HTTP 200 with the full embedded JSON
  under plain urllib once the full header set is sent (a bare
  User-Agent-only request gets HTTP 400 — that is why the header set
  matters, and it is headers, not impersonation).
- No login, no fake accounts, no cookies of any kind, no proxy, no
  anti-detect, no ban evasion. A page that answers 400/403/429, a
  checkpoint/login-wall marker, or HTML without the timeline blob is
  recorded as a per-page failure and skipped; if EVERY page fails the
  adapter raises so the sweep marks the surface failed (circuit-breaker
  semantics, task 9) instead of retrying into a flag.
- Public Pages only. Personal profiles (e.g. Rajab Butt's
  facebook.com/rajab.butt profile, Zubair's aikahanghar profile) are
  NEVER polled — only Pages. Private data is never collected: packets
  carry the public post text, the public permalink, the post's own
  creation time, and the public reaction/comment/share counts.

Candidates evaluated and rejected (evidence in the 2026-12-06 report):
- kevinzg/facebook-scraper (MIT, 3.3k stars) — DEAD: last commit
  Oct 2023 (0 commits in the last 12 months), last release 0.2.59
  (Aug 2022), 435 open issues incl. #1130 "does not return any
  posts" (open since Oct 2025, still unanswered Nov 2026); reactions
  / comments / groups need logged-in cookies per its own README.
- XD-MHLOO/facebook-gql-scraper (MIT, 127 stars, created 2026-10-08,
  anonymous mode claimed) — FAILED LIVE 2026-12-06: every profile
  lookup raises SchemaChangedError ("GraphQL schema for
  'ProfileCometHeaderQuery' required variables no longer match") on
  bbcnews and duckybhaivlogs alike; its doc-ID auto-rediscovery did
  not heal it. Authenticated mode needs a session-cookie file, which
  is excluded anyway.
- pomexplica/facebook-search-scraper (MIT, 0 stars, Nov 2026) — a
  hosted MCP endpoint fronting an Apify actor ("Run it on Apify: free
  credit on a new Apify account"): not vendored local code, needs a
  third-party account + credits -> EXCLUDED ($0 / no-account rule).
- Bright Data / SocialAPIs / ChocoData / Social Fetch / ScrapeIO /
  LurkAPI facebook-scraper APIs — hosted APIs needing an API key and
  paid credits beyond a trial allowance -> EXCLUDED ($0 rule).
- Meta Graph API, Page Public Content Access — BLOCKED, not a code
  problem: reading Pages you do not manage needs App Review + Business
  Verification (+ possible extra contracts), ~600 ranked posts/year
  per Page, and arbitrary Pages cannot even be tested in dev mode
  before approval. Meta Content Library is researchers-only (approved
  academic/non-profit, ICPSR/CASD review). No credential exists to
  wire; the unblock is a human Meta application, not a collector.

Pages: read from ``[facebook] pages`` in config.ini when present;
otherwise the verified defaults below. A page is added only after its
public Page is verified from a public source — never a personal
profile, never a guessed handle.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from mittified_monitor.core.models import AssetPacket, utcnow

# Verified live 2026-12-06 (plain urllib, no login — see header):
# duckybhaivlogs — Ducky Bhai's public Page; latest post is a reel
#   "New Branch | Four Ki Launching Per Kya Hoa? Ducky Bhai
#   #duckybhai #four #sistrology" (creation_time 1796381601).
# ThePakistanConnect — Pakistan Connect, 2.2M-follower public Page,
#   creator-drama aggregator (Rajab/Ducky reversal post 2025-12-19).
# RajabButt.pk — Rajab Butt's official store Page (fb.com/RajabButt.pk,
#   per rajabbutt.pk team page + his own video descriptions).
DEFAULT_PAGES = ("duckybhaivlogs", "ThePakistanConnect", "RajabButt.pk")

FACEBOOK_HOST = "www.facebook.com"

# SOP pacing (task 7): >= 2s between requests to the same host.
_HOST_LAST_FETCH: dict[str, float] = {}

# Honest header set: what a normal browser sends. A User-Agent string
# alone is NOT enough (facebook.com answers HTTP 400 to it); the full
# Accept / Sec-Fetch set is what turns it into HTTP 200. No cookies,
# no Authorization, no TLS impersonation anywhere here.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}

# Full phrases from Facebook's actual logged-out wall / login page.
# Bare words are NOT markers: a normal public Page's HTML contains
# "checkpoint" (a JS route, "/checkpoint/block/") and "login" dozens
# of times in scripts — substring matching on those false-positives
# every good page (found live 2026-12-06: the first live sweep failed
# all three verified pages on the bare "checkpoint" marker while the
# timeline blob was present and parseable in every one).
_LOGIN_WALL_MARKERS = (
    "you must log in",
    "log into facebook",
    "log in to facebook",
    "temporarily blocked",
    "temporarily unavailable",
)

_SCRIPT_RE = re.compile(
    r'<script type="application/json"[^>]*>(.*?)</script>', re.S)


def pages_from_config(cfg) -> list[str]:
    """Pages from ``[facebook] pages`` (comma-separated), else defaults.

    ``cfg`` is a configparser object (or None). Unknown/empty values
    fall back to the verified defaults; a leading "@" is stripped and
    a full facebook.com URL is reduced to its page slug.
    """
    raw = ""
    try:
        raw = cfg.get("facebook", "pages", fallback="") if cfg else ""
    except Exception:
        raw = ""
    pages = [normalize_page(p) for p in (raw or "").split(",")]
    pages = [p for p in pages if p]
    return pages or list(DEFAULT_PAGES)


def normalize_page(raw: str) -> str:
    """A username or any facebook.com URL -> its page slug.

    Returns "" for empty input. Only the first path segment is kept:
    ``facebook.com/duckybhaivlogs/posts/...`` -> ``duckybhaivlogs``.
    """
    text = (raw or "").strip()
    if not text:
        return ""
    lower = text.lower()
    if "facebook.com" in lower:
        if "://" not in text:
            text = "https://" + text
        path = text.split("://", 1)[1]
        path = path.split("/", 1)[1] if "/" in path else ""
        path = path.split("?", 1)[0].split("#", 1)[0].strip("/")
        return path.split("/")[0]
    slug = text.lstrip("@/").split("?", 1)[0].split("#", 1)[0].strip("/")
    return slug.split("/")[0]


def page_url(page: str) -> str:
    """Canonical public URL for a page slug."""
    return f"https://www.facebook.com/{normalize_page(page)}"


def is_login_wall_html(html: str) -> bool:
    """True when fetched HTML carries a login-wall / block marker."""
    low = (html or "").lower()
    return any(marker in low for marker in _LOGIN_WALL_MARKERS)


def _dig(obj, *keys):
    for key in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def _count(obj, field: str, count_key: str = "count"):
    """First ``{field: {count_key: int}}`` found anywhere under obj."""
    if isinstance(obj, dict):
        value = obj.get(field)
        if isinstance(value, dict) and isinstance(value.get(count_key), int):
            return value[count_key]
        for child in obj.values():
            found = _count(child, field, count_key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for child in obj:
            found = _count(child, field, count_key)
            if found is not None:
                return found
    return None


def find_timeline_json(html: str) -> dict | None:
    """First ``<script type="application/json">`` blob holding the
    page's ``timeline_list_feed_units`` data, or None.

    Returns None (not an exception) when the blob is absent — the
    caller treats that as a per-page failure, since a public Page
    without its timeline blob is either gated or layout-changed.
    """
    for match in _SCRIPT_RE.finditer(html or ""):
        blob = match.group(1)
        if "timeline_list_feed_units" not in blob:
            continue
        try:
            return json.loads(blob)
        except json.JSONDecodeError:
            continue
    return None


def relay_results(json_data: dict):
    """Yield each prefetched Relay result inside a script JSON blob.

    Same walk as the upstream MIT code: ``require[0][3][0].__bbox.
    require`` entries tagged ``RelayPrefetchedStreamCache`` carry the
    ``result`` payload. Raises ValueError/KeyError on an unexpected
    shape — the caller converts that into a per-page failure.
    """
    requires = json_data.get("require", [])
    if not requires:
        raise ValueError("Missing 'require' key in JSON data.")
    requires = requires[0][3][0].get("__bbox", {}).get("require", [])
    for require in requires:
        if "RelayPrefetchedStreamCache" in require:
            yield require[3][1].get("__bbox", {}).get("result", {})


def extract_posts(json_data: dict) -> list[dict]:
    """Timeline JSON blob -> list of raw post dicts (usually one: the
    first HTML document carries only the latest timeline post)."""
    posts: list[dict] = []
    for result in relay_results(json_data):
        timeline = _dig(result, "data", "user", "timeline_list_feed_units")
        if not isinstance(timeline, dict):
            continue
        for edge in timeline.get("edges", []) or []:
            node = (edge or {}).get("node") or {}
            if not node:
                continue
            text = _dig(
                node, "comet_sections", "content", "story",
                "comet_sections", "message", "story", "message", "text",
            )
            attachments = node.get("attachments") or []
            posts.append({
                "id": node.get("post_id") or node.get("id"),
                "url": node.get("permalink_url"),
                "creation_time": node.get("creation_time"),
                "text": text,
                "reaction_count": _count(node, "reaction_count"),
                "comment_count": _count(node, "comments", "total_count"),
                "share_count": _count(node, "share_count"),
                "media_count": len(attachments) if isinstance(
                    attachments, list) else 0,
            })
    return posts


def _iso_from_timestamp(timestamp) -> str | None:
    """Unix timestamp -> ISO-8601 UTC string, else None."""
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return None
    if ts <= 0:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(
        timespec="seconds")


def post_to_packet(post: dict, page: str,
                   now: str | None = None) -> AssetPacket | None:
    """One extracted post dict -> AssetPacket (None when unusable).

    ``text`` is the public post text; the post's own creation time
    goes in ``metrics["published"]`` (per-source filter law: fetch
    date is never a posted date — ``captured_at`` is the sweep time,
    ``published`` is the post's own timestamp). Counts are the public
    engagement numbers. A reel permalink gets ``kind="reel"``.
    """
    if not isinstance(post, dict):
        return None
    post_id = str(post.get("id") or "").strip()
    url = str(post.get("url") or "").strip()
    text = str(post.get("text") or "").strip()
    if not post_id or not url or not text:
        return None
    published = _iso_from_timestamp(post.get("creation_time"))
    metrics: dict = {"published": published, "post_id": post_id}
    for key in ("reaction_count", "comment_count", "share_count",
                "media_count"):
        value = post.get(key)
        if value is not None:
            metrics[key] = value
    kind = "reel" if "/reel/" in url else "post"
    return AssetPacket(
        packet_id=f"fb-{post_id}",
        source_url=url,
        captured_at=now or utcnow(),
        creator_handle=normalize_page(page),
        platform="facebook",
        kind=kind,
        text=text,
        metrics=metrics,
    )


class FacebookBlockedError(RuntimeError):
    """Raised when Facebook will not serve a public page at all
    (login wall / block / layout break): the surface is failed, never
    retried into a flag and never worked around with auth or stealth."""


def _default_opener(url: str) -> str:
    """Real fetch: plain stdlib urllib with the honest header set."""
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        raise FacebookBlockedError(
            f"facebook: {url} answered HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise FacebookBlockedError(
            f"facebook: {url} unreachable: {exc}") from exc


class FacebookAdapter:
    """Poll public Facebook Pages: one latest post per page per pass.

    ``surface`` is ``"facebook"`` (already in the sweep SURFACES
    list). One adapter instance covers all configured pages.
    ``opener`` is injectable (``url -> html string``) and ``sleep`` is
    injectable so tests run entirely offline. A single page failing
    (gated / layout-changed / empty) is skipped and counted in
    ``self.failed_pages``; if EVERY page fails the poll raises
    :class:`FacebookBlockedError` so the runner records the surface
    as failed (circuit-breaker semantics, task 9).
    """

    surface = "facebook"

    def __init__(self, pages=None, opener=None, sleep=None,
                 min_interval_s: float = 2.0):
        self.pages = [normalize_page(p) for p in (
            pages if pages else list(DEFAULT_PAGES))]
        self.pages = [p for p in self.pages if p] or list(DEFAULT_PAGES)
        self._opener = opener or _default_opener
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        self._last_fetch = 0.0
        self.failed_pages: list[str] = []

    def _pace(self) -> None:
        # Instance clock AND the shared per-host clock (same pattern as
        # rss.py): two adapters must never hit facebook.com back-to-back.
        now = time.monotonic()
        wait = 0.0
        elapsed = now - self._last_fetch
        if elapsed < self._min_interval_s:
            wait = max(wait, self._min_interval_s - elapsed)
        host_elapsed = now - _HOST_LAST_FETCH.get(FACEBOOK_HOST, 0.0)
        if host_elapsed < self._min_interval_s:
            wait = max(wait, self._min_interval_s - host_elapsed)
        if wait > 0:
            self._sleep(wait)
        self._last_fetch = time.monotonic()
        _HOST_LAST_FETCH[FACEBOOK_HOST] = self._last_fetch

    def _fetch_page(self, page: str) -> list[AssetPacket]:
        """One page -> its latest-post packets ([] when unusable).

        Raises FacebookBlockedError only for transport-level blocks;
        a missing timeline blob or an unparsable post is a quiet [] so
        one gated page does not fail the whole surface.
        """
        url = page_url(page)
        self._pace()
        html = self._opener(url)
        # The timeline blob is the ground truth: a public Page that
        # serves it is provably not walled, whatever stray words its
        # scripts contain. Only a blob-less page is classified by the
        # wall markers (wall vs layout change).
        blob = find_timeline_json(html)
        if blob is None:
            if is_login_wall_html(html):
                raise FacebookBlockedError(
                    f"facebook: {url} served a login wall")
            return []
        try:
            posts = extract_posts(blob)
        except (ValueError, KeyError, TypeError, IndexError):
            return []
        now = utcnow()
        packets = []
        for post in posts:
            packet = post_to_packet(post, page, now=now)
            if packet is not None:
                packets.append(packet)
        return packets

    def poll(self, ctx) -> list[AssetPacket]:
        """SurfaceAdapter protocol: one bounded pass over the pages."""
        now = ctx.now if ctx is not None and ctx.now else utcnow()
        packets: list[AssetPacket] = []
        self.failed_pages = []
        for page in self.pages:
            try:
                page_packets = self._fetch_page(page)
            except FacebookBlockedError:
                self.failed_pages.append(page)
                continue
            if not page_packets:
                self.failed_pages.append(page)
                continue
            for packet in page_packets:
                packet.captured_at = now
                packets.append(packet)
        if not packets and self.failed_pages:
            raise FacebookBlockedError(
                "facebook: all pages failed ("
                + ", ".join(self.failed_pages) + ") — login wall, "
                "block, or layout change; no bypass attempted")
        return packets
