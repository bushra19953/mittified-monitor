"""YouTube Data API v3 comment adapter (SOP tasks 49/51/78 — phase 2).

This is the ONE honest automated route to real YouTube comment text.

## What the numbers are (verified 2026-12-06, not from memory)

Source: Google's official YouTube Data API docs, fetched live
2026-12-06 (see ``QUOTA_SOURCES`` below):

- Default quota per Google Cloud project: **10,000 units/day** combined
  for all methods except ``search.list`` and ``videos.insert``, which
  have their own buckets of **100 calls/day each**. Quotas reset at
  **midnight Pacific Time**.
  (https://developers.google.com/youtube/v3/determine_quota_cost)
- ``commentThreads.list`` costs **1 unit per call** (each extra page
  costs 1 unit more; even invalid requests cost at least 1 unit).
- ``commentThreads.list`` returns up to **100 top-level comment
  threads per page** (``maxResults`` 1–100, default 20); with
  ``part=snippet,replies`` each thread also carries up to 5 replies.
  ``comments.list`` (replies beyond those 5) also costs 1 unit per
  call, up to 100 replies per page.
  (https://developers.google.com/youtube/v3/docs/commentThreads/list)
- Public comment threads on public videos can be read with **an API
  key only — no OAuth**. The OAuth scope on the reference page applies
  to authorized requests only.
- Price: Google lists **no price** for the API — you pay in quota,
  not money. Setup is a free Google Cloud project with the YouTube
  Data API v3 enabled, plus an API key. No billing step appears in
  Google's official setup flow
  (https://developers.google.com/youtube/v3/getting-started).
- Caveat, same page: comment threads **for a community post**
  (``postId``) are in a pilot phase limited to approved Google Cloud
  projects, with broader access planned for General Availability in
  2027. This adapter uses ``videoId`` only — the long-standing public
  route — and never touches ``postId``.

## What that buys Mittified

- 1 unit = up to 100 top-level comments (+ up to 5 replies each).
- Full default quota = up to 10,000 pages/day = up to 1,000,000
  top-level comments/day in theory.
- Realistic Mittified load: 30 live YouTube videos x 1 page
  (first 100, newest first) = 30 units per sweep; 12 sweeps/day
  (2h cycles) = 360 units/day = **3.6% of the default quota**.
  Even 100 videos x 12 sweeps = 1,200 units/day = 12%.
- ``search.list`` is never needed: video IDs come from the RSS feeds
  the sweep already reads, so the 100/day search bucket is untouched.

## What this module does NOT do

- It never runs without a key. The key slot is EMPTY by design:
  :func:`load_api_key` reads ``MITTIFIED_YOUTUBE_API_KEY`` (env) or a
  key file the operator creates; :class:`YoutubeCommentClient`
  refuses to start without one and raises
  :class:`MissingApiKeyError` carrying the exact setup steps.
  No key is stored in this repo, in any fixture, or in any test.
- It never writes a comment, likes, or replies (writes cost 50 units
  and need OAuth — out of scope, never attempted).
- It never retries into a flag: on HTTP 403 ``quotaExceeded`` /
  ``rateLimitExceeded`` or HTTP 429 the circuit breaker pauses the
  adapter until the next Pacific-midnight reset (CONTRACT task 9)
  and raises :class:`ApiPausedError`.
- Pacing: >= 2s between calls (CONTRACT task 7), jittered by the
  caller. Only ``urllib`` from the standard library is used — no new
  dependency (``requirements.txt`` stays pytest + playwright).

## Privacy (task 59)

Only PUBLIC video comments are fetched (``moderationStatus=published``
is the API default; the adapter never requests held/spam or
members-only comments, and never passes any credential beyond the
API key). Fetched comments are public data, so they enter the s06
detectors with ``source="public"`` — the same gate every other
detector enforces (see :mod:`privacy`).
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9
    ZoneInfo = None  # type: ignore

from .comment_models import Comment, CommentThread

API_BASE = "https://www.googleapis.com/youtube/v3/commentThreads"
PT_TZ = ZoneInfo("America/Los_Angeles") if ZoneInfo else timezone.utc

#: Google's default daily allocation for all non-search, non-upload
#: methods, in quota units (verified 2026-12-06).
DEFAULT_DAILY_UNITS = 10_000
#: Conservative slice of that budget this adapter may spend per day.
#: 500 units = 500 comment pages = up to 50,000 top-level comments —
#: far above Mittified's realistic load, far below the project cap,
#: leaving headroom for any other method sharing the project.
DEFAULT_BUDGET_UNITS = 500
#: Cost of one commentThreads.list / comments.list call, in units.
UNIT_COST_PER_PAGE = 1
#: Max top-level threads per page the API returns.
MAX_RESULTS = 100
#: SOP first-50-comment gap mining (task 78): one page covers it.
GAP_MINING_PAGE_SIZE = 50
#: Pacing floor between API calls (CONTRACT task 7).
MIN_INTERVAL_S = 2.0

QUOTA_SOURCES = {
    "quota_calculator": "https://developers.google.com/youtube/v3/determine_quota_cost",
    "comment_threads": "https://developers.google.com/youtube/v3/docs/commentThreads/list",
    "getting_started": "https://developers.google.com/youtube/v3/getting-started",
    "verified_on": "2026-12-06",
}

#: Exact ask for the operator. Shown verbatim by MissingApiKeyError.
KEY_SETUP_STEPS = (
    "YouTube Data API key — NOT YET CREATED (this adapter ships with "
    "the key slot empty on purpose).\n"
    "Create it in YOUR OWN Google account (not the Mittified channel's "
    "login — task 3 isolation):\n"
    "  1. Go to https://console.cloud.google.com and create a NEW "
    "Google Cloud project (free; no billing step in Google's setup flow).\n"
    "  2. In that project open API Library, enable 'YouTube Data API v3'.\n"
    "  3. Under Credentials create an API key (restrict it to "
    "'YouTube Data API v3' when prompted).\n"
    "  4. Set the env var MITTIFIED_YOUTUBE_API_KEY to that key, or "
    "save it (key only, one line) to youtube_api_key.txt in the data "
    "folder and pass its path as key_file.\n"
    "  5. Never paste the key into chat, a ticket, or this repo.\n"
    "Cost: $0 — Google lists no price; the limit is the 10,000 "
    "units/day default quota (see module docstring for sources)."
)


class MissingApiKeyError(RuntimeError):
    """No YouTube Data API key configured — adapter refuses to run."""


class QuotaExhaustedError(RuntimeError):
    """The adapter's own daily unit budget is spent — stop, do not call."""


class ApiPausedError(RuntimeError):
    """Circuit breaker tripped (403 quota/rate-limit or 429): paused
    until the next Pacific-midnight quota reset. Never retry into it."""

    def __init__(self, message: str, *, paused_until_pt: str = ""):
        super().__init__(message)
        self.paused_until_pt = paused_until_pt


class ApiError(RuntimeError):
    """A non-quota API failure (bad key, bad video id, HTTP 5xx, ...)."""


# ---------------------------------------------------------------------------
# Quota ledger (flat JSON file — CONTRACT task 5: plain flat files)
# ---------------------------------------------------------------------------

class QuotaLedger:
    """Daily unit accounting, reset at midnight Pacific Time.

    State file (JSON): ``{"date_pt": "YYYY-MM-DD", "units_used": int,
    "paused_until_pt": "ISO timestamp or ''", "pause_reason": ""}``.
    A new Pacific day zeroes the spend and clears the pause. The file
    lives next to the other flat data files; pass its path explicitly.
    """

    def __init__(self, path: str | Path, *, now=None):
        self.path = Path(path)
        self._now = now  # injectable clock for tests: () -> datetime
        self._state = self._load()

    # -- clock -------------------------------------------------------------
    def _now_pt(self) -> datetime:
        now = self._now() if self._now else datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return now.astimezone(PT_TZ)

    @staticmethod
    def _pt_date(dt: datetime) -> str:
        return dt.strftime("%Y-%m-%d")

    @staticmethod
    def _next_midnight_pt(dt: datetime) -> datetime:
        nxt = (dt + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0)
        return nxt

    # -- persistence -------------------------------------------------------
    def _load(self) -> dict:
        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(state, dict):
                return self._fresh_state()
            return state
        except (OSError, ValueError):
            return self._fresh_state()

    def _fresh_state(self) -> dict:
        return {"date_pt": "", "units_used": 0,
                "paused_until_pt": "", "pause_reason": ""}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self._state, indent=2), encoding="utf-8")

    def _rollover_if_new_day(self) -> None:
        today = self._pt_date(self._now_pt())
        if self._state.get("date_pt") != today:
            self._state = {"date_pt": today, "units_used": 0,
                           "paused_until_pt": "", "pause_reason": ""}
            self._save()

    # -- public API --------------------------------------------------------
    @property
    def units_used(self) -> int:
        self._rollover_if_new_day()
        return int(self._state.get("units_used") or 0)

    @property
    def date_pt(self) -> str:
        self._rollover_if_new_day()
        return str(self._state.get("date_pt") or "")

    def remaining(self, budget: int = DEFAULT_BUDGET_UNITS) -> int:
        """Units left in today's budget (never negative)."""
        return max(0, budget - self.units_used)

    def is_paused(self) -> bool:
        self._rollover_if_new_day()
        until = self._state.get("paused_until_pt") or ""
        if not until:
            return False
        try:
            until_dt = datetime.fromisoformat(until)
        except ValueError:
            return False
        return self._now_pt() < until_dt

    @property
    def pause_reason(self) -> str:
        return str(self._state.get("pause_reason") or "")

    def spend(self, units: int) -> int:
        """Record ``units`` spent (Google charges even invalid requests
        >= 1 unit). Returns the new total. Persists immediately."""
        if units < 0:
            raise ValueError(f"cannot spend negative units: {units}")
        self._rollover_if_new_day()
        self._state["units_used"] = int(self._state.get("units_used") or 0) + units
        self._save()
        return int(self._state["units_used"])

    def check(self, budget: int = DEFAULT_BUDGET_UNITS,
              units_needed: int = UNIT_COST_PER_PAGE) -> None:
        """Raise before any call when the budget or breaker forbids it."""
        if self.is_paused():
            raise ApiPausedError(
                "YouTube comment adapter is PAUSED until "
                f"{self._state.get('paused_until_pt')}: "
                f"{self.pause_reason}. Do not retry before then.",
                paused_until_pt=str(self._state.get("paused_until_pt") or ""),
            )
        if self.remaining(budget) < units_needed:
            raise QuotaExhaustedError(
                f"Daily comment budget spent: {self.units_used}/{budget} "
                "units used (Pacific day "
                f"{self.date_pt}). Next budget at midnight Pacific Time. "
                "No further API calls today.")

    def pause_until_reset(self, reason: str) -> str:
        """Trip the circuit breaker until the next Pacific midnight.
        Returns the ISO timestamp it pauses until."""
        until = self._next_midnight_pt(self._now_pt())
        self._rollover_if_new_day()
        self._state["paused_until_pt"] = until.isoformat()
        self._state["pause_reason"] = reason
        self._save()
        return until.isoformat()


# ---------------------------------------------------------------------------
# Key loading (slot is empty until the operator creates a key)
# ---------------------------------------------------------------------------

def load_api_key(*, key_file: str | Path | None = None) -> str:
    """Return the YouTube Data API key, or "" when none is configured.

    Order: ``MITTIFIED_YOUTUBE_API_KEY`` env var, then ``key_file``
    (one line, key only). The file is never created by this code.
    """
    import os

    key = (os.environ.get("MITTIFIED_YOUTUBE_API_KEY") or "").strip()
    if key:
        return key
    if key_file:
        try:
            key = Path(key_file).read_text(encoding="utf-8").strip()
        except OSError:
            key = ""
    return key


# ---------------------------------------------------------------------------
# URL / response parsing (pure — unit-testable without any network)
# ---------------------------------------------------------------------------

_WATCH_RE = re.compile(r"[?&]v=([\w-]{11})")
_SHORTS_RE = re.compile(r"/(?:shorts|live|embed)/([\w-]{11})")
_SHORT_URL_RE = re.compile(r"youtu\.be/([\w-]{11})")


def video_id_from_url(url: str) -> str:
    """Extract the 11-char video id from a watch / Shorts / youtu.be URL.

    Raises ValueError when no id is found — never guess an id.
    """
    url = (url or "").strip()
    for pattern in (_WATCH_RE, _SHORTS_RE, _SHORT_URL_RE):
        match = pattern.search(url)
        if match:
            return match.group(1)
    raise ValueError(f"no YouTube video id found in URL: {url!r}")


def _strip_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", text).strip()


def _parse_comment(raw: dict, *, video_id: str, post_url: str,
                   is_reply: bool = False) -> Comment:
    snip = (raw or {}).get("snippet") or {}
    text = (snip.get("textOriginal") or "").strip()
    if not text:
        text = _strip_html(snip.get("textDisplay") or "")
    return Comment(
        comment_id=str(raw.get("id") or ""),
        platform="youtube",
        post_url=post_url,
        post_id=video_id,
        author_handle=str(snip.get("authorDisplayName") or ""),
        text=text,
        likes=int(snip.get("likeCount") or 0),
        reply_count=0 if is_reply else int(snip.get("totalReplyCount") or 0),
        is_pinned=False,
        created_at=str(snip.get("publishedAt") or ""),
        is_creator_reply=False,
        source="public",
    )


def parse_comment_thread_page(payload: dict, *, video_id: str,
                              creator_handle: str = "",
                              captured_at: str = "") -> tuple[CommentThread, str | None]:
    """Parse one ``commentThreads.list`` response page into a thread.

    Returns ``(thread, next_page_token)``. ``part=replies`` threads
    carry up to 5 replies each, parsed as follow-on Comments in the
    same thread (reply_count on the top-level comment is preserved
    from the API's totalReplyCount). Unknown/missing fields degrade
    to "" / 0 — never crash the sweep on one odd thread.
    """
    post_url = f"https://www.youtube.com/watch?v={video_id}"
    comments: list[Comment] = []
    for item in (payload or {}).get("items") or []:
        top = ((item or {}).get("snippet") or {}).get("topLevelComment") or {}
        if not top:
            continue
        comments.append(_parse_comment(
            top, video_id=video_id, post_url=post_url))
        for reply in ((item or {}).get("replies") or {}).get("comments") or []:
            comments.append(_parse_comment(
                reply, video_id=video_id, post_url=post_url, is_reply=True))
    thread = CommentThread(
        thread_id=f"yt-{video_id}",
        platform="youtube",
        post_url=post_url,
        post_id=video_id,
        creator_handle=creator_handle,
        comments=comments,
        captured_at=captured_at,
    )
    return thread, (payload or {}).get("nextPageToken")


# ---------------------------------------------------------------------------
# Quota math (pure — the numbers the operator plans with)
# ---------------------------------------------------------------------------

def estimate_units(video_count: int, *, pages_per_video: int = 1) -> int:
    """Quota units for ``video_count`` videos at ``pages_per_video``
    pages each (1 unit per page). One page = up to 100 top-level
    comments, so the default 1 page/video already covers SOP task 78's
    first-50 mining twice over."""
    if video_count < 0 or pages_per_video < 1:
        raise ValueError("video_count >= 0 and pages_per_video >= 1 required")
    return int(video_count) * int(pages_per_video) * UNIT_COST_PER_PAGE


def estimate_comments(units: int) -> int:
    """Upper bound on top-level comments ``units`` can buy (100/page)."""
    return max(0, int(units)) * MAX_RESULTS


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

def _default_transport(url: str, params: dict, *, timeout: int = 30):
    """Real HTTP GET via urllib. Returns (status, parsed_json_dict)."""
    query = urllib.parse.urlencode(params)
    req = urllib.request.Request(f"{url}?{query}", method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:
            payload = {}
        return exc.code, payload
    except urllib.error.URLError as exc:
        raise ApiError(f"network error calling YouTube API: {exc}") from exc


class YoutubeCommentClient:
    """Fetch real public YouTube comments with quota accounting.

    ``transport`` is injectable for tests: ``fn(url, params) ->
    (status, payload_dict)``. The default transport is the real
    ``urllib`` one. ``sleep`` is injectable so tests never wait.
    """

    def __init__(self, api_key: str, ledger: QuotaLedger, *,
                 transport=None, sleep=None,
                 budget: int = DEFAULT_BUDGET_UNITS,
                 min_interval_s: float = MIN_INTERVAL_S):
        key = (api_key or "").strip()
        if not key:
            raise MissingApiKeyError(KEY_SETUP_STEPS)
        self.api_key = key
        self.ledger = ledger
        self.transport = transport or _default_transport
        self.sleep = sleep or time.sleep
        self.budget = budget
        self.min_interval_s = max(0.0, min_interval_s)
        self._last_call_at: float | None = None

    # -- internals ---------------------------------------------------------
    def _pace(self) -> None:
        if self._last_call_at is None or self.min_interval_s <= 0:
            return
        wait = self.min_interval_s - (time.monotonic() - self._last_call_at)
        if wait > 0:
            self.sleep(wait)

    def _call(self, params: dict) -> dict:
        """One API call: budget check, pacing, spend, breaker on 403/429."""
        self.ledger.check(self.budget)
        self._pace()
        self._last_call_at = time.monotonic()
        status, payload = self.transport(API_BASE, params)
        # Google charges every request >= 1 unit, even failed ones.
        self.ledger.spend(UNIT_COST_PER_PAGE)
        if status == 200:
            return payload
        errors = ((payload or {}).get("error") or {}).get("errors") or []
        reasons = {str(e.get("reason") or "") for e in errors}
        message = str(((payload or {}).get("error") or {}).get("message") or "")
        if status in (403, 429) and reasons & {
                "quotaExceeded", "rateLimitExceeded", "userRateLimitExceeded"}:
            until = self.ledger.pause_until_reset(
                f"HTTP {status} {sorted(reasons)}: {message}")
            raise ApiPausedError(
                f"YouTube API quota/rate limit hit (HTTP {status}, "
                f"{sorted(reasons)}). Circuit breaker: paused until "
                f"midnight Pacific Time ({until}). No retry before then.",
                paused_until_pt=until,
            )
        if status == 403 and "keyInvalid" in reasons:
            raise ApiError(
                "YouTube API key rejected (keyInvalid). Check the key in "
                "MITTIFIED_YOUTUBE_API_KEY / youtube_api_key.txt — "
                "it may be mistyped, restricted to another API, or deleted "
                "in Google Cloud Console.")
        raise ApiError(
            f"YouTube API call failed (HTTP {status}): {message or payload}")

    # -- public API --------------------------------------------------------
    def fetch_threads(self, video_id: str, *, max_pages: int = 1,
                      order: str = "time",
                      max_results: int = MAX_RESULTS,
                      creator_handle: str = "") -> CommentThread:
        """Fetch comment threads for one public video.

        ``order="time"`` (newest first) is the default: SOP task 78
        mines the FIRST 50 comments, and newest-first is what catches
        a brewing gap today rather than the video's all-time top
        comments. ``order="relevance"`` is accepted for top-comment
        mining. ``max_pages`` caps spend: each page costs 1 unit and
        the ledger stops the fetch when the budget runs out.
        """
        video_id = (video_id or "").strip()
        if not re.fullmatch(r"[\w-]{11}", video_id):
            raise ValueError(
                f"not a YouTube video id (11 chars expected): {video_id!r}")
        if order not in ("time", "relevance"):
            raise ValueError(f"order must be 'time' or 'relevance': {order!r}")
        if not 1 <= max_results <= MAX_RESULTS:
            raise ValueError(
                f"max_results must be 1..{MAX_RESULTS}: {max_results}")
        if max_pages < 1:
            raise ValueError(f"max_pages must be >= 1: {max_pages}")

        all_comments: list[Comment] = []
        page_token: str | None = None
        for _ in range(max_pages):
            params = {
                "part": "snippet,replies",
                "videoId": video_id,
                "maxResults": str(max_results),
                "order": order,
                "textFormat": "plainText",
                "key": self.api_key,
            }
            if page_token:
                params["pageToken"] = page_token
            payload = self._call(params)
            thread, page_token = parse_comment_thread_page(
                payload, video_id=video_id, creator_handle=creator_handle)
            all_comments.extend(thread.comments)
            if not page_token:
                break
        return CommentThread(
            thread_id=f"yt-{video_id}",
            platform="youtube",
            post_url=f"https://www.youtube.com/watch?v={video_id}",
            post_id=video_id,
            creator_handle=creator_handle,
            comments=all_comments,
        )

    def fetch_first_50(self, video_id: str, **kwargs) -> CommentThread:
        """SOP task 78 shape: one page, newest first, capped at 50
        comments for gap mining (the page holds up to 100; the gap
        miner in :mod:`comment_gap` takes the first 50)."""
        thread = self.fetch_threads(
            video_id, max_pages=1, order="time",
            max_results=GAP_MINING_PAGE_SIZE, **kwargs)
        return thread
