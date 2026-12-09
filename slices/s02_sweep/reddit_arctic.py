"""Reddit adapter via the Arctic Shift public archive API (task 13 support).

SECOND attempt at Reddit (2026-12-06), GitHub-first. The first attempt
proved Reddit's own public routes dead: ``.rss`` 404s with an empty
"Not Found" Atom feed (ended 2026-11-13), unauthenticated ``.json``
403s, and ``old.reddit.com`` 302s to login / 403s. This adapter does
NOT touch reddit.com at all. It reads the Arctic Shift archive
(github.com/ArthurHeitmann/arctic_shift — ~2,007 stars, 110 forks,
last push 2026-11-14, not archived; no LICENSE file at the repo root),
a free, no-auth, open-source Pushshift successor whose public search
API serves real public Reddit posts:

    GET https://arctic-shift.photon-reddit.com/api/posts/search
        ?subreddit=<name>&after=<YYYY-MM-DD>&sort=desc&limit=<n>

Verified live 2026-12-06 ~02:00 UTC: HTTP 200 for r/Pakistan with the
newest post 0.4h old — near-real-time for active subreddits, not a
stale dump. No login, no session/cookie, no stealth, no proxy, no key,
no payment. Original code written for this project (no vendored code);
only the public API is consumed.

Routes evaluated and REJECTED (see verification/expansion_log.md for
the full table):

* Reddit ``.rss`` / ``.json`` / old.reddit — dead (403/404/login).
* PRAW + official Reddit Data API — free tier is 100 QPM non-commercial,
  but Reddit stopped accepting new API-access requests on 2026-10-31,
  starts removing unregistered apps 2027-01-12, and ends public API
  access in March 2027. There is no new app to register, and this
  project must not register credentials anyway.
* RSS-Bridge Reddit bridge (Unlicense, 9.4k stars, active) — its
  default path is the same dead unauthenticated ``.json`` endpoint
  (403); its OAuth path needs the approved app above, which no longer
  exists for new users.
* PullPush.io (free no-auth Pushshift successor) — live 2026-12-06:
  HTTP 429 on every query, including a retry after 60s: "Rate limit
  exceeded. This website does not provide free scraping resources for
  agents. Please contact the administrator on Discord if you're
  interested in a paid scraping service." Paid-only for agents now.
* URS / YARS / scrapi-reddit / reddit-universal-scraper — all ride the
  dead ``.json`` endpoint or PRAW/OAuth, so they inherit the same block.
* Redlib / RSSHub Reddit routes — front-ends over the same blocked
  reddit.com HTML/JSON surface; no independent data source.

Caveats, stated plainly (do not paper over them):

* Arctic Shift is a one-person volunteer project; its own docs say
  "No uptime or performance guarantees :)". It 422s with
  ``"Timeout. Maybe slow down a bit"`` on some subreddits (r/Lahore
  failed twice live 2026-12-06 while r/Pakistan/r/PAK/r/Karachi
  returned 200) — a per-subreddit failure must never fail the whole
  sweep, so this adapter contains it and only raises when EVERY
  subreddit fails.
* The same 422 is a TRANSIENT server-side timeout on the comments
  endpoint too — proven live 2026-12-06 (defect B): comments for
  posts 1ydw8js and 1ydzdz0 both 422d with
  ``{"data": null, "error": "Timeout. Maybe slow down a bit"}``, yet
  minutes later the identical requests (bare id, ``t3_``-prefixed id,
  limit 25) returned HTTP 200 — and a post that had returned 200
  earlier (1ydulqn) 422d on a re-try in the same session. The 422 is
  post-independent: it says nothing about the post (not deleted, not
  a bad id — both defect posts are live with ``num_comments`` 0 and
  return ``{"data": []}`` on success). ``fetch_comments_for_post``
  therefore retries a timeout 422 with backoff (2 retries), and
  ``fetch_comments`` never raises for per-post failures at all — a
  timed-out post is skipped with its reason recorded in
  ``last_errors`` and the run continues. The old code discarded the
  HTTPError body, so the timeout looked like a bad per-post request;
  the body text is now carried into every error message.
* Scores / comment counts are frozen at ingest time (live sample: every
  fresh post showed score 1). Treat ``metrics["score"]`` as an ingest
  snapshot, never as live votes.
* The archive also holds removed/deleted content. This adapter only
  ever queries recent posts and skips ``[deleted]`` authors, so a
  packet always carries a real author for attribution (task 17).

Comments (added 2026-12-06, same route — no new dependency):

    GET https://arctic-shift.photon-reddit.com/api/comments/search
        ?link_id=<bare post id>&limit=<n>&sort=desc

Verified live 2026-12-06 ~07:15 PKT: HTTP 200 for post 1ydulqn
(r/karachi, num_comments 3 at ingest) returned all 3 real comments
(real commenters, real bodies, real created_utc); the bare ``link_id``
and the ``t3_``-prefixed form both work. A fresh post with 0 comments
(1ydybmu) returns HTTP 200 with ``{"data": []}`` — empty, not an error.
Comment packets carry platform="reddit", kind="comment" (the core
``AssetPacket.kind`` comment lists ``comment_thread``; ``comment`` is
the per-comment kind this slice writes — core does not validate kind,
and the distinction matters for SOP tasks 49–58, which work on
individual comments, not threads).

Noise pruning (SOP task 55) applied at ingest, documented here:

* ``[deleted]`` / ``[removed]`` authors and bodies are skipped — no
  attribution, no text, nothing to monitor.
* ``AutoModerator`` comments are skipped: they are bot removal
  notices ("Your submission has been automatically removed..."),
  not discussion. Verified live: post 1ydwowy's only comment is one.
* Empty bodies are skipped.

Freshness + cap + circuit breaker (2026-12-09): the morning sweep
ground through ALL 165 stored Reddit post ids (~3 posts/min while
Arctic Shift 422-timed-out on every request, ~50 min for zero
packets). ``post_ids_from_packets`` now takes the sweep time and
returns only posts captured within ``window_hours`` (default 24h),
newest first, capped at ``max_posts`` (default 30) — see
freshness.py. ``fetch_comments`` stops the phase after
``max_consecutive_timeouts`` (default 3) server-timeout failures in
a row and records the trip instead of grinding the rest of the list.
"""

from __future__ import annotations

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from mittified_monitor.core.models import AssetPacket, utcnow
from mittified_monitor.core.store import JsonlStore

# Dual import context: under `python -m mittified_monitor` the slices/
# dir is on sys.path (package form works); slice tests run with the
# slice dir itself on sys.path (bare form works).
try:
    from s02_sweep.freshness import (
        DEFAULT_COMMENTS_MAX_ITEMS,
        DEFAULT_COMMENTS_WINDOW_HOURS,
        fresh_rows,
    )
except ImportError:  # noqa: E402
    from freshness import (  # noqa: E402
        DEFAULT_COMMENTS_MAX_ITEMS,
        DEFAULT_COMMENTS_WINDOW_HOURS,
        fresh_rows,
    )

BASE_URL = "https://arctic-shift.photon-reddit.com"
REDDIT_URL = "https://www.reddit.com"

# Default watchlist: subreddits with verified live Arctic Shift data in
# a 7-day window (2026-12-06). r/DuckyBhai, r/RajabButt and
# r/PakistaniYouTubers returned 200 with ZERO posts in all of 2026 —
# they do not exist as active communities, so they are not listed.
# r/Lahore 422-timed-out twice live; excluded until it proves stable.
DEFAULT_SUBREDDITS = ("Pakistan", "PAK", "Karachi")

# Pacing: >= 2s per host (SOP task 7), shared across adapter instances
# like rss.py's host clock.
_HOST_LAST_FETCH: dict[str, float] = {}

_DELETED_AUTHORS = {"", "[deleted]", "[removed]", None}

# Bodies with no monitorable content (archived removal placeholders).
_DELETED_BODIES = {"", "[deleted]", "[removed]"}

# Moderation-bot notices, not discussion (SOP task 55 noise pruning).
_BOT_AUTHORS = {"AutoModerator"}

# Backoff between retries of a server-side timeout 422 on the
# comments endpoint (defect B, 2026-12-06). The endpoint itself says
# "slow down a bit": the first retry waits 5s, the second 10s, each
# on top of the >= 2s host pacing. A retry that still times out is a
# skip, not a failure of the run (see fetch_comments).
_COMMENT_TIMEOUT_BACKOFF_S = (5.0, 10.0)

# Circuit breaker for a timeout storm (2026-12-09): after this many
# CONSECUTIVE server-timeout failures, fetch_comments stops attempting
# further posts this sweep. The 2026-12-09 morning sweep ground
# through all 165 stored post ids at ~3 posts/min (each 422 cost 3
# attempts x pacing + backoff) for zero packets; with the breaker the
# worst case is 3 posts x ~21s ≈ 1 min, then the phase ends and the
# sweep moves on. A single isolated timeout is still retried (defect
# B); only a streak trips the breaker. Non-timeout failures reset
# the streak — they are per-post, not a sick service.
DEFAULT_MAX_CONSECUTIVE_TIMEOUTS = 3


class ArcticShiftTimeoutError(RuntimeError):
    """Final failure of a comments fetch on Arctic Shift's server-side
    timeout (HTTP 422, body "Timeout. Maybe slow down a bit") after
    all retries. A distinct type (still a RuntimeError) so
    ``fetch_comments`` can count consecutive timeouts for its circuit
    breaker without string-matching error text."""


def _http_error_detail(exc: urllib.error.HTTPError) -> str:
    """Best-effort server error text from an HTTPError body.

    Arctic Shift reports server-side timeouts as HTTP 422 with a JSON
    body ``{"data": null, "error": "Timeout. Maybe slow down a bit"}``.
    ``urllib`` raises HTTPError without that body, so without reading
    it the failure looks like a bad per-post request — it is not.
    Returns the server's ``error`` string when present, else the raw
    body (truncated), else the HTTP reason phrase. Never raises: a
    missing/unreadable body degrades to the reason phrase.
    """
    try:
        raw = exc.read()
    except Exception:
        raw = b""
    if raw:
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return raw.decode("utf-8", "replace")[:200]
        if isinstance(payload, dict) and payload.get("error"):
            return str(payload["error"])[:200]
    return exc.reason or f"HTTP {exc.code}"


def _is_server_timeout(exc: urllib.error.HTTPError, detail: str) -> bool:
    """True when the error is Arctic Shift's transient server timeout:
    HTTP 422 whose body says "Timeout..." — retryable, and says
    nothing about the post itself (defect B)."""
    return exc.code == 422 and "timeout" in detail.lower()


# Bare post id inside a reddit post URL:
# .../r/<sub>/comments/<post_id>/<slug>/
_POST_ID_RE = re.compile(r"/comments/([A-Za-z0-9]+)/")


def _post_to_packet(post: dict, now: str) -> AssetPacket | None:
    """One Arctic Shift post dict -> AssetPacket (None when unusable)."""
    post_id = str(post.get("id") or "").strip()
    title = str(post.get("title") or "").strip()
    author = post.get("author")
    permalink = str(post.get("permalink") or "").strip()
    if not post_id or not title or author in _DELETED_AUTHORS:
        return None
    if permalink:
        url = REDDIT_URL + permalink
    else:
        url = str(post.get("url") or "").strip()
    if not url:
        return None
    try:
        created = int(post.get("created_utc") or 0)
    except (TypeError, ValueError):
        created = 0
    published = (
        datetime.fromtimestamp(created, tz=timezone.utc).isoformat()
        if created
        else ""
    )
    key = f"reddit|{post_id}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    packet_id = f"reddit-{int(digest[:12], 16) % 10**10:010d}"
    metrics: dict = {
        "published": published,
        "score": post.get("score"),
        "num_comments": post.get("num_comments"),
        "subreddit": post.get("subreddit") or "",
        "source": "arctic_shift",
        "permalink": permalink,
    }
    selftext = str(post.get("selftext") or "").strip()
    if selftext:
        metrics["selftext_excerpt"] = selftext[:300]
    return AssetPacket(
        packet_id=packet_id,
        source_url=url,
        captured_at=now,
        creator_handle=str(author).strip(),
        platform="reddit",
        kind="post",
        text=title,
        metrics=metrics,
    )


def _comment_to_packet(comment: dict, now: str) -> AssetPacket | None:
    """One Arctic Shift comment dict -> AssetPacket (None when unusable).

    Skips deleted/removed authors and bodies, empty bodies, and the
    AutoModerator removal notice (see module docstring). ``kind`` is
    ``"comment"`` — one packet per comment, not per thread.
    """
    comment_id = str(comment.get("id") or "").strip()
    author = comment.get("author")
    body = str(comment.get("body") or "").strip()
    if not comment_id or author in _DELETED_AUTHORS:
        return None
    if author in _BOT_AUTHORS or body in _DELETED_BODIES:
        return None
    permalink = str(comment.get("permalink") or "").strip()
    if permalink:
        url = REDDIT_URL + permalink
    else:
        # Fall back to the parent post URL + comment id.
        link_permalink = str(comment.get("link_permalink") or "").strip()
        if not link_permalink:
            return None
        url = link_permalink.rstrip("/") + f"/{comment_id}/"
    try:
        created = int(comment.get("created_utc") or 0)
    except (TypeError, ValueError):
        created = 0
    published = (
        datetime.fromtimestamp(created, tz=timezone.utc).isoformat()
        if created
        else ""
    )
    link_id = str(comment.get("link_id") or "").strip()
    post_id = link_id[3:] if link_id.startswith("t3_") else link_id
    key = f"reddit|comment|{comment_id}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    packet_id = f"reddit-{int(digest[:12], 16) % 10**10:010d}"
    metrics: dict = {
        "published": published,
        "score": comment.get("score"),
        "post_id": post_id,
        "parent_id": comment.get("parent_id") or "",
        "depth": comment.get("depth"),
        "subreddit": comment.get("subreddit") or "",
        "source": "arctic_shift",
        "link_permalink": str(comment.get("link_permalink") or ""),
    }
    return AssetPacket(
        packet_id=packet_id,
        source_url=url,
        captured_at=now,
        creator_handle=str(author).strip(),
        platform="reddit",
        kind="comment",
        text=body,
        metrics=metrics,
    )


def post_ids_from_packets(packets, now=None,
                          window_hours: int = DEFAULT_COMMENTS_WINDOW_HOURS,
                          max_posts: int | None = None) -> list[str]:
    """Bare Reddit post ids from stored post packets.

    Accepts dicts (as read from packets.jsonl) or AssetPacket objects.
    Only platform="reddit" kind="post" rows contribute; anything else
    is ignored. Read-only — the input is never modified.

    ``now=None`` (default) is the legacy behaviour: every post id in
    first-seen order, uncapped. Pass the sweep time as ``now`` to get
    the fresh-only selection (2026-12-09 fix): only posts captured
    within ``window_hours`` of ``now`` are returned, newest first,
    capped at ``max_posts`` — see freshness.py. Rows without a
    parseable ``captured_at`` are excluded when filtering. The cap
    applies after dedupe in both modes.
    """
    rows = list(packets or [])
    if now is not None:
        rows = fresh_rows(rows, now, window_hours=window_hours)
    seen: set[str] = set()
    ids: list[str] = []
    for row in rows:
        if isinstance(row, AssetPacket):
            platform, kind = row.platform, row.kind
            url = row.source_url
            permalink = row.metrics.get("permalink") or ""
        elif isinstance(row, dict):
            platform, kind = row.get("platform"), row.get("kind")
            url = str(row.get("source_url") or "")
            permalink = str((row.get("metrics") or {}).get("permalink") or "")
        else:
            continue
        if platform != "reddit" or kind != "post":
            continue
        match = _POST_ID_RE.search(url) or _POST_ID_RE.search(permalink)
        if not match:
            continue
        post_id = match.group(1)
        if post_id not in seen:
            seen.add(post_id)
            ids.append(post_id)
            if max_posts is not None and len(ids) >= max(0, int(max_posts)):
                break
    return ids


class ArcticShiftAdapter:
    """Poll recent posts from public subreddits via Arctic Shift.

    ``surface`` is ``"reddit"``. ``subreddits`` are plain subreddit
    names (no ``r/`` prefix). ``window_hours`` bounds recency; the
    ``after`` date is derived from the sweep time, never from fetch time.
    """

    surface = "reddit"

    def __init__(self, subreddits=None, window_hours: int = 48,
                 limit_per_subreddit: int = 25,
                 base_url: str = BASE_URL, opener=None, sleep=None,
                 min_interval_s: float = 2.0):
        self.subreddits = tuple(subreddits or DEFAULT_SUBREDDITS)
        self.window_hours = window_hours
        self.limit_per_subreddit = limit_per_subreddit
        self.base_url = base_url.rstrip("/")
        self._opener = opener or self._default_opener
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        self._last_fetch = 0.0
        # Per-subreddit errors from the last fetch(), in run order.
        # A contained failure must stay visible (live lesson 2026-12-06:
        # r/Karachi returned 0 in one pass while returning 25 in the
        # next, with no trace in the sweep report) — the runner only
        # counts packets, so the adapter prints each failure to stderr
        # and keeps it here for callers to inspect.
        self.last_errors: list[str] = []
        # Comments circuit-breaker state (2026-12-09): set by
        # fetch_comments when consecutive server timeouts trip it.
        self.comments_breaker_tripped: bool = False
        self.comments_posts_tried: int = 0

    @staticmethod
    def _default_opener(url: str) -> bytes:
        req = urllib.request.Request(url, headers={
            "User-Agent": "MittifiedMonitor/1.0 (public archive reader)",
        })
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read()

    def _pace(self) -> None:
        now = time.monotonic()
        host = urllib.parse.urlparse(self.base_url).netloc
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

    def _after_date(self, now: str) -> str:
        """YYYY-MM-DD ``window_hours`` before the sweep time."""
        try:
            moment = datetime.fromisoformat(now.replace("Z", "+00:00"))
        except ValueError:
            moment = datetime.now(timezone.utc)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return (moment - timedelta(hours=self.window_hours)).date().isoformat()

    def _fetch_subreddit(self, subreddit: str, after: str,
                         now: str) -> list[AssetPacket]:
        query = urllib.parse.urlencode({
            "subreddit": subreddit,
            "after": after,
            "sort": "desc",
            "limit": self.limit_per_subreddit,
        })
        url = f"{self.base_url}/api/posts/search?{query}"
        self._pace()
        try:
            raw = self._opener(url)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(
                f"Arctic Shift HTTP {exc.code} for r/{subreddit}: "
                f"{_http_error_detail(exc)}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(
                f"Arctic Shift unreachable for r/{subreddit}: {exc}"
            ) from exc
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise RuntimeError(
                f"Arctic Shift bad JSON for r/{subreddit}: {exc}") from exc
        if not isinstance(payload, dict) or payload.get("data") is None:
            # Arctic Shift reports server-side timeouts as
            # {"data": null, "error": "Timeout. Maybe slow down a bit"}
            # with HTTP 422 — a real failure, never silent empty data.
            raise RuntimeError(
                f"Arctic Shift error for r/{subreddit}: "
                f"{payload.get('error', 'unexpected response') if isinstance(payload, dict) else 'unexpected response'}")
        return [p for p in (
            _post_to_packet(post, now)
            for post in payload["data"]
            if isinstance(post, dict)
        ) if p is not None]

    def fetch(self, now: str | None = None) -> list[AssetPacket]:
        """Fetch all configured subreddits. A single subreddit failing
        (timeout / HTTP error) is contained: its error is recorded and
        the rest still run. Raises only when EVERY subreddit fails, so
        the sweep runner records the surface as failed instead of
        silently reporting zero packets."""
        now = now or utcnow()
        after = self._after_date(now)
        packets: list[AssetPacket] = []
        errors: list[str] = []
        self.last_errors = errors
        for subreddit in self.subreddits:
            try:
                found = self._fetch_subreddit(subreddit, after, now)
            except RuntimeError as exc:
                errors.append(str(exc))
                print(f"ArcticShift: r/{subreddit} failed: {exc}",
                      file=sys.stderr)
                continue
            packets.extend(found)
        if not packets and errors:
            raise RuntimeError("Arctic Shift: all subreddits failed: "
                               + "; ".join(errors))
        return packets

    def poll(self, ctx) -> list[AssetPacket]:
        """SurfaceAdapter protocol: delegate to fetch with sweep time."""
        return self.fetch(now=ctx.now or None)

    # -- comments -----------------------------------------------------

    def fetch_comments_for_post(self, post_id: str, now: str | None = None,
                                limit: int = 25,
                                max_retries: int = 2) -> list[AssetPacket]:
        """Newest comments (up to ``limit``) under one real post id.

        ``GET /api/comments/search?link_id=<bare id>&sort=desc``.
        A post with no comments returns ``{"data": []}`` — an empty
        list, not an error. Raises RuntimeError on HTTP / JSON /
        archive-error responses, same as ``_fetch_subreddit``.

        A server-side timeout (HTTP 422, body "Timeout. Maybe slow
        down a bit") is transient and post-independent — the identical
        request succeeds minutes later (defect B, 2026-12-06) — so it
        is retried up to ``max_retries`` times with backoff
        (5s, then 10s, on top of host pacing) before giving up. Any
        other HTTP error raises immediately, with the server's error
        text in the message.
        """
        post_id = str(post_id or "").strip()
        if not post_id:
            raise ValueError("fetch_comments_for_post: empty post id")
        if post_id.startswith("t3_"):
            post_id = post_id[3:]
        now = now or utcnow()
        query = urllib.parse.urlencode({
            "link_id": post_id,
            "sort": "desc",
            "limit": max(1, int(limit)),
        })
        url = f"{self.base_url}/api/comments/search?{query}"
        attempts = 1 + max(0, int(max_retries))
        raw: bytes | None = None
        for attempt in range(1, attempts + 1):
            self._pace()
            try:
                raw = self._opener(url)
                break
            except urllib.error.HTTPError as exc:
                detail = _http_error_detail(exc)
                if (_is_server_timeout(exc, detail)
                        and attempt < attempts):
                    backoff = _COMMENT_TIMEOUT_BACKOFF_S[
                        min(attempt - 1,
                            len(_COMMENT_TIMEOUT_BACKOFF_S) - 1)]
                    print(f"ArcticShift comments: {post_id} timed out "
                          f"(attempt {attempt}/{attempts}); retrying "
                          f"in {backoff:g}s: {detail}",
                          file=sys.stderr)
                    self._sleep(backoff)
                    continue
                suffix = (f" (after {attempt} attempts)"
                          if attempt > 1 else "")
                if _is_server_timeout(exc, detail):
                    raise ArcticShiftTimeoutError(
                        f"Arctic Shift HTTP {exc.code} for comments on "
                        f"{post_id}: {detail}{suffix}") from exc
                raise RuntimeError(
                    f"Arctic Shift HTTP {exc.code} for comments on "
                    f"{post_id}: {detail}{suffix}") from exc
            except urllib.error.URLError as exc:
                raise RuntimeError(
                    f"Arctic Shift unreachable for comments on {post_id}: "
                    f"{exc}") from exc
        assert raw is not None  # opener either returns bytes or raises
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise RuntimeError(
                f"Arctic Shift bad JSON for comments on {post_id}: "
                f"{exc}") from exc
        if not isinstance(payload, dict) or payload.get("data") is None:
            raise RuntimeError(
                f"Arctic Shift error for comments on {post_id}: "
                f"{payload.get('error', 'unexpected response') if isinstance(payload, dict) else 'unexpected response'}")
        return [p for p in (
            _comment_to_packet(comment, now)
            for comment in payload["data"]
            if isinstance(comment, dict)
        ) if p is not None]

    def fetch_comments(self, post_ids, now: str | None = None,
                       limit_per_post: int = 25,
                       max_retries: int = 2,
                       max_consecutive_timeouts: int = DEFAULT_MAX_CONSECUTIVE_TIMEOUTS) -> list[AssetPacket]:
        """Comments for many posts. A single post failing (timeout /
        HTTP error) is contained like ``fetch``: its error is recorded
        in ``last_errors`` and printed to stderr, and the rest still
        run. Comments are enrichment, not the sweep itself, so this
        NEVER raises for per-post failures — not even when every post
        fails (defect B: a transient 422 storm across all posts must
        not abort the run). An empty result with errors recorded is a
        reportable outcome, never a silent one: callers check
        ``last_errors`` / the collect report's ``errors``. An empty
        ``post_ids`` returns [].

        Circuit breaker (2026-12-09): after
        ``max_consecutive_timeouts`` server-timeout failures in a row
        the phase stops — the service is sick, and grinding the rest
        of the list at ~3 posts/min buys nothing. The trip is recorded
        in ``last_errors``, ``comments_breaker_tripped`` is set, and
        the packets collected so far are returned. A success or a
        non-timeout failure resets the streak. ``comments_posts_tried``
        counts the posts actually attempted (fewer than len(post_ids)
        when the breaker trips).
        """
        now = now or utcnow()
        packets: list[AssetPacket] = []
        errors: list[str] = []
        self.last_errors = errors
        self.comments_breaker_tripped = False
        self.comments_posts_tried = 0
        consecutive_timeouts = 0
        for post_id in post_ids:
            self.comments_posts_tried += 1
            try:
                found = self.fetch_comments_for_post(
                    post_id, now=now, limit=limit_per_post,
                    max_retries=max_retries)
            except ArcticShiftTimeoutError as exc:
                consecutive_timeouts += 1
                errors.append(str(exc))
                print(f"ArcticShift comments: {post_id} failed: {exc}",
                      file=sys.stderr)
                if consecutive_timeouts >= max(1, int(max_consecutive_timeouts)):
                    self.comments_breaker_tripped = True
                    # Phase-level trip, NOT a per-post error: it must
                    # not inflate posts_failed (len(last_errors)).
                    print("ArcticShift comments: circuit breaker tripped "
                          f"({consecutive_timeouts} consecutive server "
                          "timeouts); stopping comments for this sweep",
                          file=sys.stderr)
                    break
                continue
            except (RuntimeError, ValueError) as exc:
                consecutive_timeouts = 0
                errors.append(str(exc))
                print(f"ArcticShift comments: {post_id} failed: {exc}",
                      file=sys.stderr)
                continue
            consecutive_timeouts = 0
            packets.extend(found)
        return packets


def collect_comments_for_packets(packets_path: str, out_path: str,
                                 adapter: ArcticShiftAdapter | None = None,
                                 max_posts: int | None = None,
                                 limit_per_post: int = 25,
                                 now: str | None = None,
                                 window_hours: int = DEFAULT_COMMENTS_WINDOW_HOURS,
                                 max_consecutive_timeouts: int = DEFAULT_MAX_CONSECUTIVE_TIMEOUTS) -> dict:
    """Read post packets (read-only), fetch their comments, append the
    comment packets to ``out_path`` as JSONL via the core store.

    Only posts captured within ``window_hours`` of ``now`` are
    attempted (freshness filter, 2026-12-09 — the whole-store list
    ground the 2026-12-09 morning sweep), newest first, capped at
    ``max_posts``. Returns a run report: ``{"post_ids": [...],
    "posts_tried": n, "posts_failed": n, "comment_packets": n,
    "per_post": {post_id: count}, "errors": [...],
    "breaker_tripped": bool}``. ``post_ids`` is the fresh+capped
    selection; ``posts_tried`` is how many were actually attempted
    (fewer when the timeout circuit breaker trips). A post whose
    comments call fails (e.g. a server-side timeout 422 after
    retries) is skipped with its reason in ``errors`` — the report
    is still returned, never raised. The input file is only read,
    never written.
    """
    adapter = adapter or ArcticShiftAdapter()
    rows: list[dict] = []
    with open(packets_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    post_ids = post_ids_from_packets(
        rows, now=now, window_hours=window_hours, max_posts=max_posts)
    packets = adapter.fetch_comments(
        post_ids, now=now, limit_per_post=limit_per_post,
        max_consecutive_timeouts=max_consecutive_timeouts)
    out_dir, out_name = os.path.split(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    # JsonlStore appends ".jsonl" to the name itself; strip it so the
    # packets land at exactly out_path.
    stem = out_name[:-6] if out_name.endswith(".jsonl") else out_name
    store = JsonlStore(stem, base=out_dir)
    for packet in packets:
        store.append(asdict(packet))
    per_post: dict[str, int] = {}
    for packet in packets:
        key = packet.metrics.get("post_id") or ""
        per_post[key] = per_post.get(key, 0) + 1
    return {
        "post_ids": post_ids,
        "posts_tried": getattr(adapter, "comments_posts_tried",
                               len(post_ids)),
        "posts_failed": len(adapter.last_errors),
        "comment_packets": len(packets),
        "per_post": per_post,
        "errors": list(adapter.last_errors),
        "breaker_tripped": bool(getattr(
            adapter, "comments_breaker_tripped", False)),
    }


def main(argv=None) -> int:
    """CLI: fetch comments for reddit posts already in a packets file.

    Example (from the project root, scratch output only — the
    coordinator wires the live store)::

        PYTHONPATH=src:slices/s02_sweep python -m reddit_arctic \\
            --packets data_live/packets.jsonl \\
            --out scratch/packets.jsonl --max-posts 3 --limit 25
    """
    parser = argparse.ArgumentParser(
        description="Fetch Reddit comments for stored post packets "
                    "via Arctic Shift (public archive, no auth).")
    parser.add_argument("--packets", required=True,
                        help="input packets.jsonl (read-only)")
    parser.add_argument("--out", required=True,
                        help="output packets.jsonl (comment packets "
                             "appended)")
    parser.add_argument("--max-posts", type=int, default=None,
                        help="cap on posts to fetch comments for")
    parser.add_argument("--window-hours", type=int, default=24,
                        help="only posts captured within this many hours "
                             "of now are attempted (freshness filter, "
                             "2026-12-09)")
    parser.add_argument("--limit", type=int, default=25,
                        help="max comments per post")
    parser.add_argument("--min-interval-s", type=float, default=2.0,
                        help="pacing between requests (>= 2s per SOP)")
    args = parser.parse_args(argv)
    adapter = ArcticShiftAdapter(min_interval_s=args.min_interval_s)
    report = collect_comments_for_packets(
        args.packets, args.out, adapter=adapter,
        max_posts=args.max_posts, limit_per_post=args.limit,
        now=utcnow(), window_hours=args.window_hours)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
