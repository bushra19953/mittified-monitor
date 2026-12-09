"""YouTube community-post collector (task: close the /post/ gap).

GITHUB-FIRST verdict, proven live 2026-12-09 (this VM, no login):

- yt-dlp CANNOT do this. The community tab resolves as a playlist
  but returns 0 text entries: its ``_post_thread_entries`` yields only
  a post's video/playlist attachments, never the post text — and a
  text-only post yields nothing at all. Proven against ground truth:
  Khabri 2.0's community page carries 16 real posts with text
  (first: ``UgkxDg9c9ArbuDSKxqeyxlcTLX63Oi19zJdQ``, "Finally 100k
  Alhumdulilah..", 3 years ago) while yt-dlp returns 0 entries for
  the same URL (and 1 video attachment via the channel-id form).
  Ducky Bhai's page carries 0 posts — that 0 is real, not a miss.
- The YouTube Data API CANNOT do it either: Google's own docs say
  the channel bulletin feature was removed and ``activities.list``
  no longer returns bulletins (since 2020-05-18). No API key would
  help; this is not a blocked-on-key route, it is a dead route.
- The route that DOES work is the public community page itself:
  ``GET https://www.youtube.com/channel/{id}/community`` returns
  HTTP 200 with the page's ``ytInitialData`` JSON, which carries
  every ``backstagePostThreadRenderer`` with the post's real text,
  post id and relative publish time. Plain GET, stdlib ``urllib``
  only — no login, no cookies, no session, no API key, no
  impersonation, no proxy. Same pattern as ``facebook.py`` (fetch a
  public page, read its embedded data).

Live roster check 2026-12-09 (first page, newest first): 3 of the
12 roster channels post to the tab — Khabri 2.0 (16 posts, newest
"2 months ago"), Soomro Says (16, newest "10 days ago",
"4THRIVES COMEBACK WATCH HERE"), Maaz Safder World (16, newest
"6 hours ago"). The other 9 channels (Mittified, Awesamo Family,
Shahveer Jafry, Zulqarnain Sikandar, Ukhano, Rahim Pardesi,
Ali Gul Pir, Thugs of Pakistan, Ducky Bhai) show 0 posts.

TIMESTAMP GAP (honest, structural): no absolute publish timestamp
exists anywhere in the public page data. The single-post page
(``/post/<postId>``) was checked too — zero ``timestamp`` /
``dateText`` / ``absolute`` fields; only ``publishedTimeText``
("6 hours ago", "3 years ago (edited)"). So ``metrics["published"]``
holds an ISO time APPROXIMATED from the relative text (month = 30
days, year = 365 days) and is always flagged
``metrics["published_approximate"] = True`` with the raw text kept
in ``metrics["published_relative"]``. Per-source filter law: the
approximation is labelled as one — fetch date is never a posted
date, and an approximate posted date is never presented as exact.
An unparseable value keeps the raw string and sets
``metrics["published_parse_failed"] = True`` (same convention as
rss.py); the packet is never dropped over a bad date.

What this adapter does NOT do (hard boundaries, unchanged):
- No login, no cookies, no session token of any kind.
- No impersonation, no proxy, no anti-detect, no ban evasion.
  A consent page / challenge / bot-wall response raises so the
  sweep marks the surface failed (circuit-breaker semantics,
  task 9) instead of retrying into a flag.
- No pagination: first page only, newest first, capped at
  ``max_posts_per_channel`` (default 5) per channel per sweep.
  Community posts are rare (3 of 12 channels post at all), so the
  first page covers the fresh signal.
- Metadata + public text only: packets carry the post text, the
  ``/post/<postId>`` URL, the author's public display name, the
  relative publish time and its approximation. No media bytes.

Channel ids come from the SAME source of truth as the RSS feeds —
``channels_from_config`` parses them out of ``[mirrors] youtube``
in config.ini, so there is no second list to drift.
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from mittified_monitor.core.models import AssetPacket, utcnow

DEFAULT_MAX_POSTS_PER_CHANNEL = 5

YOUTUBE_HOST = "www.youtube.com"
# Shared per-host clock (same pattern as rss.py / youtube_comments.py):
# two adapters must never hit youtube.com back-to-back.
_HOST_LAST_FETCH: dict[str, float] = {}

_COMMUNITY_URL = "https://www.youtube.com/channel/{channel_id}/community"
_POST_URL = "https://www.youtube.com/post/{post_id}"
_CHANNEL_ID_RE = re.compile(r"channel_id=([A-Za-z0-9_-]+)")
_INITIAL_DATA_RE = re.compile(
    r"var ytInitialData = (\{.*?\});</script>", re.S)

# The consent interstitial's exact title. Substring markers like
# "captcha" / "challenge" / "consent" are USELESS here: a real
# community page carries all three as ordinary words in YouTube's
# JS payload (verified live 2026-12-09: "consent" 5x, "captcha" 2x,
# "challenge" 3x on Khabri 2.0's page), so scanning for them fails
# every real channel. The wall signals that DO work: the fetcher
# landing on consent.youtube.com (redirect), a non-200 status, or a
# page without the community tab's ytInitialData.
_CONSENT_TITLE = "Before you continue to YouTube"

_RELATIVE_RE = re.compile(
    r"^\s*(?:just now|(\d+)\s+"
    r"(second|minute|hour|day|week|month|year)s?\s+ago)"
    r"(?:\s*\(edited\))?\s*$",
    re.IGNORECASE)
_RELATIVE_UNITS = {
    "second": lambda n: timedelta(seconds=n),
    "minute": lambda n: timedelta(minutes=n),
    "hour": lambda n: timedelta(hours=n),
    "day": lambda n: timedelta(days=n),
    "week": lambda n: timedelta(weeks=n),
    "month": lambda n: timedelta(days=30 * n),
    "year": lambda n: timedelta(days=365 * n),
}


def _parse_iso(value: str | None) -> datetime | None:
    """ISO-8601 string -> aware datetime, else None."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(
            str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def parse_relative_time(text: str | None,
                        now: datetime | None = None) -> datetime | None:
    """Relative publish text ("6 hours ago") -> approximate datetime.

    Returns None when the text is not a relative time. "just now"
    maps to ``now``. Months/years are inherently vague (30/365 days);
    the caller MUST flag the result as approximate.
    """
    if not text:
        return None
    match = _RELATIVE_RE.match(str(text).strip())
    if not match:
        return None
    base = now or datetime.now(timezone.utc)
    if match.group(1) is None:
        return base
    amount = int(match.group(1))
    unit = match.group(2).lower()
    return base - _RELATIVE_UNITS[unit](amount)


def _text_from_runs(runs) -> str:
    """contentText / publishedTimeText ``runs`` -> joined plain text."""
    if not isinstance(runs, list):
        return ""
    return "".join(str(run.get("text") or "")
                   for run in runs if isinstance(run, dict)).strip()


def _walk_renderers(node, found: list) -> None:
    """Collect every backstagePostThreadRenderer in a parsed page."""
    if isinstance(node, dict):
        renderer = node.get("backstagePostThreadRenderer")
        if isinstance(renderer, dict):
            found.append(renderer)
        for value in node.values():
            _walk_renderers(value, found)
    elif isinstance(node, list):
        for value in node:
            _walk_renderers(value, found)


def _attachment_type(post: dict) -> str:
    """Kind of attachment on a community post ('' when text-only)."""
    attachment = post.get("backstageAttachment")
    if not isinstance(attachment, dict):
        return ""
    if "videoRenderer" in attachment:
        return "video"
    if "playlistRenderer" in attachment:
        return "playlist"
    if "backstageImageRenderer" in attachment:
        return "image"
    if "pollRenderer" in attachment:
        return "poll"
    return "other"


def extract_posts(html: str) -> list[dict]:
    """Parse a community page's ytInitialData into raw post dicts.

    Each dict carries ``post_id``, ``text``, ``published_relative``,
    ``author`` and ``attachment``. Raises RuntimeError when the page
    is not a usable community page (consent interstitial, missing
    data, bad JSON) — the caller treats that as a failed channel,
    never as "no posts".
    """
    if not html or not isinstance(html, str):
        raise RuntimeError(
            "youtube_community: empty community page response")
    if _CONSENT_TITLE in html[:5000]:
        raise RuntimeError(
            "youtube_community: consent interstitial on the community "
            "page — no bypass attempted")
    match = _INITIAL_DATA_RE.search(html)
    if not match:
        raise RuntimeError(
            "youtube_community: no ytInitialData on the community page")
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            "youtube_community: ytInitialData is not valid JSON"
            f" ({exc})") from exc
    threads: list = []
    _walk_renderers(data, threads)
    posts: list[dict] = []
    for thread in threads:
        post = thread.get("post", {}).get("backstagePostRenderer")
        if not isinstance(post, dict):
            continue
        post_id = str(post.get("postId") or "").strip()
        if not post_id:
            continue
        text = _text_from_runs(
            post.get("contentText", {}).get("runs"))
        published = _text_from_runs(
            post.get("publishedTimeText", {}).get("runs"))
        author = _text_from_runs(
            post.get("authorText", {}).get("runs"))
        posts.append({
            "post_id": post_id,
            "text": text,
            "published_relative": published,
            "author": author,
            "attachment": _attachment_type(post),
        })
    return posts


def post_to_packet(post: dict, *, channel_id: str,
                   now: str | None = None) -> AssetPacket | None:
    """One parsed community post -> AssetPacket (None when unusable).

    ``kind`` is always ``"post"`` and ``source_url`` is the canonical
    ``/post/<postId>`` URL — the same shape rss.py already keeps for
    a Community URL, so s07/s08 treat it as a text-post receipt, never
    a video receipt. ``creator_handle`` is the author's public display
    name from the page (fallback: the channel id). The publish time
    is approximate by construction (see module docstring) and flagged
    as such; an unparseable relative time keeps the raw text and sets
    ``published_parse_failed`` instead of dropping the packet.
    """
    if not isinstance(post, dict):
        return None
    post_id = str(post.get("post_id") or "").strip()
    text = str(post.get("text") or "").strip()
    if not post_id or not text:
        return None
    published_relative = str(post.get("published_relative") or "").strip()
    now_dt = _parse_iso(now) or datetime.now(timezone.utc)
    published_dt = parse_relative_time(published_relative, now=now_dt)
    metrics: dict = {
        "published_relative": published_relative,
        "channel_id": channel_id,
        "post_id": post_id,
    }
    if published_dt is not None:
        published_iso = published_dt.isoformat(timespec="seconds")
        metrics["published"] = published_iso
        metrics["published_iso"] = published_iso
        # The public page carries relative time only — this ISO is an
        # approximation from it, never an exact publish timestamp.
        metrics["published_approximate"] = True
    elif published_relative:
        metrics["published"] = published_relative
        metrics["published_parse_failed"] = True
    else:
        metrics["published"] = ""
    attachment = str(post.get("attachment") or "").strip()
    if attachment:
        metrics["attachment"] = attachment
    return AssetPacket(
        packet_id=f"youtube-community-{post_id}",
        source_url=_POST_URL.format(post_id=post_id),
        captured_at=now or utcnow(),
        creator_handle=str(post.get("author") or "").strip() or channel_id,
        platform="youtube",
        kind="post",
        text=text,
        metrics=metrics,
    )


def channels_from_config(cfg) -> list[str]:
    """Channel ids from the ``[mirrors] youtube`` RSS feed URLs.

    Same source of truth as the video feeds, so the community pass
    can never drift from the roster. A missing/unreadable section
    returns [] — the caller decides what that means.
    """
    if cfg is None or not cfg.has_section("mirrors"):
        return []
    ids: list[str] = []
    seen: set[str] = set()
    for url in (u.strip() for u in
                cfg.get("mirrors", "youtube", fallback="").split(",")):
        match = _CHANNEL_ID_RE.search(url)
        if not match:
            continue
        channel_id = match.group(1)
        if channel_id not in seen:
            seen.add(channel_id)
            ids.append(channel_id)
    return ids


def _default_fetcher(url: str) -> str:
    """Real community-page fetch: plain GET, stdlib only, 30s timeout.

    No cookies, no auth headers, no impersonation. The User-Agent is
    a plain browser string (the page is public HTML, not an API).
    A redirect onto consent.youtube.com or a non-200 status raises
    as a login wall / blocked failure — never retried, never worked
    around.
    """
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/126.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            if "consent.youtube.com" in resp.geturl():
                raise RuntimeError(
                    "youtube_community: redirected to consent.youtube.com "
                    "— login wall, no bypass attempted")
            if resp.status != 200:
                raise RuntimeError(
                    "youtube_community: community page returned HTTP "
                    f"{resp.status}")
            return resp.read().decode("utf-8", errors="replace")
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(
            f"youtube_community: fetch failed for {url} "
            f"({type(exc).__name__}: {exc})") from exc


class YoutubeCommunityAdapter:
    """Fetch newest community posts for the roster YouTube channels.

    ``surface`` is ``"youtube"`` (already in the sweep SURFACES list),
    so the pass order puts it with the YouTube feeds. ``channel_ids``
    is an explicit list; when None the adapter reads the ids from
    ``[mirrors] youtube`` in ``ctx.config``. ``fetcher`` is injectable
    (``url -> html text``) so tests run entirely offline; ``sleep``
    is injectable for the same reason. Per-channel outcomes are
    counted on the instance: ``channels_ok`` (posts found),
    ``channels_empty`` (page parsed, no posts — a normal outcome for
    the 9 roster channels that never post), ``channels_failed``
    (fetch/parse error, skipped). A failure on ONE channel must not
    abort the pass; ``poll`` raises only when EVERY channel failed,
    so the runner records the surface as failed instead of silently
    reporting zero packets.
    """

    surface = "youtube"

    def __init__(self, channel_ids=None,
                 max_posts_per_channel: int = DEFAULT_MAX_POSTS_PER_CHANNEL,
                 fetcher=None, sleep=None, min_interval_s: float = 2.0):
        self.channel_ids = list(channel_ids) if channel_ids else None
        self.max_posts_per_channel = max(1, int(max_posts_per_channel))
        self._fetcher = fetcher or _default_fetcher
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        self._last_fetch = 0.0
        self.skipped = 0  # posts dropped (empty text / no post id)
        self.channels_ok = 0
        self.channels_empty = 0
        self.channels_failed = 0

    def _pace(self) -> None:
        # Instance clock AND the shared per-host clock (same pattern as
        # rss.py / youtube_comments.py): two adapters must never hit
        # youtube.com back-to-back.
        now = time.monotonic()
        wait = 0.0
        elapsed = now - self._last_fetch
        if elapsed < self._min_interval_s:
            wait = max(wait, self._min_interval_s - elapsed)
        host_elapsed = now - _HOST_LAST_FETCH.get(YOUTUBE_HOST, 0.0)
        if host_elapsed < self._min_interval_s:
            wait = max(wait, self._min_interval_s - host_elapsed)
        if wait > 0:
            self._sleep(wait)
        self._last_fetch = time.monotonic()
        _HOST_LAST_FETCH[YOUTUBE_HOST] = self._last_fetch

    def _fetch_channel(self, channel_id: str) -> list[dict] | None:
        """Raw posts for one channel (None on a per-channel failure)."""
        url = _COMMUNITY_URL.format(channel_id=channel_id)
        self._pace()
        try:
            html = self._fetcher(url)
        except Exception:
            self.channels_failed += 1
            return None
        try:
            return extract_posts(html)
        except RuntimeError:
            self.channels_failed += 1
            return None

    def poll(self, ctx) -> list[AssetPacket]:
        """SurfaceAdapter protocol: one bounded pass over the channels.

        A failure on one channel skips just that channel (counted in
        ``channels_failed``). The poll raises only when every channel
        failed, so the runner records the surface as failed instead
        of silently reporting zero packets. Zero posts on a channel
        is a normal outcome (most roster channels never post) and is
        counted in ``channels_empty``, never an error.
        """
        now = ctx.now or utcnow() if ctx is not None else utcnow()
        channel_ids = self.channel_ids
        if channel_ids is None:
            cfg = getattr(ctx, "config", None) if ctx is not None else None
            channel_ids = channels_from_config(cfg)
        packets: list[AssetPacket] = []
        for channel_id in channel_ids:
            posts = self._fetch_channel(channel_id)
            if posts is None:
                continue
            if not posts:
                self.channels_empty += 1
                continue
            self.channels_ok += 1
            for post in posts[: self.max_posts_per_channel]:
                packet = post_to_packet(
                    post, channel_id=channel_id, now=now)
                if packet is None:
                    self.skipped += 1
                    continue
                packets.append(packet)
        if (channel_ids and self.channels_failed >= len(channel_ids)
                and not packets):
            raise RuntimeError(
                "youtube_community: every channel failed "
                f"({self.channels_failed}/{len(channel_ids)}) — "
                "no bypass attempted")
        return packets
