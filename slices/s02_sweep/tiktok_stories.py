"""TikTok STORIES collector via TikTok's public web story API — stdlib
only, no yt-dlp, no login, no cookies.

Proven live 2026-12-06, this VM, plain ``urllib`` GET + one browser
User-Agent header — no cookies, no session, no msToken, no X-Bogus
signature, no Referer needed (UA-only answers), no impersonation,
no proxy, no stealth:

* Presence: the public profile page
  (``https://www.tiktok.com/@<handle>``) embeds
  ``__UNIVERSAL_DATA_FOR_REHYDRATION__`` JSON whose
  ``webapp.user-detail.userInfo.user`` carries the numeric author id
  (``id``) AND the story flag ``UserStoryStatus`` (1 = an active
  story is up, 0 = none). Verified live: ``@charlidamelio`` = 1,
  ``@duckybhai`` = 0, ``@raajabbutt1`` = 0, ``@tiktok`` = 0,
  ``@khaby.lame`` = 0, ``@zachking`` = 0, ``@bellapoarch`` = 0,
  ``@addisonre`` = 0, ``@mrbeast`` = 0.
* Items: ``GET https://www.tiktok.com/api/story/item_list/`` with
  gallery-dl's parameter set (authorId = numeric user id,
  loadBackward=false, count=5, cursor=0, plus the plain web-client
  base params aid=1988 / app_name=tiktok_web / device_platform=
  web_pc / region=US / random device_id + verifyFp — random client
  identifiers, not a session). Verified live 2026-12-06:
  ``@charlidamelio`` (UserStoryStatus=1) -> HTTP 200, status_code 0,
  TotalCount=1, one real story item id 7715871739749698830,
  createTime 1796491442 (~9h before the probe), stats playCount
  471500 / diggCount 13100, and its own ``story.ExpiredAt``
  1796577842000 ms (= createTime + 24h exactly). ``@duckybhai``
  (UserStoryStatus=0) -> HTTP 200, status_code 0, TotalCount=0, no
  itemList — the empty control behaves as an empty list, not an
  error, so "no story up" is a clean zero, never a failure.

Dead ends recorded with their exact errors (same VM, same day):
* ``/api/user/detail/?uniqueId=...&aid=1988...`` -> HTTP 200 with a
  ZERO-byte body (empty, no JSON) for both uniqueId and secUid
  variants. The profile page's rehydration blob is the working
  source for the author id instead.
* ``/api/story/item_list/?secUid=...`` (wrong key) -> HTTP 400
  ``{"status_code": 10201, "status_msg": "missing required
  fields..."}``. The endpoint wants ``authorId`` (numeric), not
  secUid. Same 400 for ``/api/aweme/v1/aweme/story_list/``,
  ``/api/aweme/v1/aweme/story/``, ``/api/user/story/`` and
  ``/api/stories/`` with secUid params — all answered HTTP 200
  ``{"status_code": 0, "status_msg": "url doesn't match"}`` (the
  endpoint path itself is not routed that way).
* ``/api/post/item_list/?secUid=...`` -> HTTP 200, zero-byte body.
* yt-dlp 2026.12.06's TikTok extractor has NO story support: its
  ``tiktok.py`` contains no story code at all (grep: only
  "facestoriesbyleenabh" as a creator name and "history_len" as a
  param). It CAN extract a story once handed its /video/ URL
  (verified live: ``@charlidamelio/video/7715871739749698830`` ->
  full metadata, timestamp 1796491442, view_count 472000, exit 0),
  because a story is just an aweme — but it has no story discovery,
  so it cannot find stories. Discovery is this adapter's job.
* gallery-dl (mikf/gallery-dl, GPL-2.0) is the PATTERN SOURCE for
  the endpoint + parameter set (its ``TiktokStoriesExtractor`` uses
  exactly ``story/item_list`` + ``authorId``/``loadBackward``/
  ``count`` + ``TiktokStoryTimeCursor``), but the tool itself is NOT
  adopted: it solves TikTok's JS challenge (``_solve_challenge`` —
  hashcash + cookie-setting) and assumes a cookie jar, both outside
  this project's boundaries. The adapter below re-implements only
  the plain-GET parameter set, with no challenge solving and no
  cookies at all.

What this adapter does NOT do (hard boundaries, unchanged):
- No ``--cookies`` / cookie file, no username/password, no session
  token, no msToken of any kind. The request carries no Cookie or
  Authorization header anywhere (asserted in tests).
- No signature generation (no X-Bogus / a_bogus / X-Gnarly):
  the plain endpoint answers without it, so none is computed. If
  TikTok ever starts requiring a signature or token to answer, that
  is a boundary failure to report — never a signer to add.
- No JS-challenge solving, no impersonation, no proxy, no
  anti-detect, no ban evasion. A handle whose stories cannot be
  read is skipped and counted; if EVERY handle fails the poll
  raises so the sweep marks the surface failed (circuit-breaker
  semantics, task 9) instead of retrying into a flag.
- Metadata only: no video bytes, no media downloads. Packets carry
  the public caption (often empty for stories), the creator, the
  story's own creation time, its expiry, and the public counts.

Packet shape: platform="tiktok", kind="story", creator_handle =
the story author, source_url = the story's canonical /video/ URL,
text = the story caption (``desc``, empty when the story has none),
metrics carry published / expires_at (the item's own
``story.ExpiredAt`` when present, else published + 24h — the story
lifetime) / view/like/comment/share/collect counts / duration /
is_video / music title.

Wiring (for the coordinator — this module touches no config file):
- Handles come from ``[tiktok] handles`` via ``handles_from_config``
  (same list as the clip adapter). Suggested config (NOT applied
  here): ``[tiktok] stories_enabled = true``; the coordinator adds
  the key to config.py DEFAULTS + data_live/config.ini and
  constructs the adapter in the sweep wiring.
- The adapter's ``surface`` is "tiktok" and its runner dedupe key
  is ``feed_url = "tiktok-stories"`` so a sweep pass can run the
  clip adapter AND this adapter side by side (the runner skips a
  second adapter whose (surface, source) key repeats).
"""

from __future__ import annotations

import json
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from mittified_monitor.core.models import AssetPacket, utcnow

# TikTok's public web story-list endpoint (the same one the public
# website's story viewer calls, and the one gallery-dl's
# TiktokStoriesExtractor uses — see module docstring).
API_BASE = "https://www.tiktok.com/api/story/item_list/"
PROFILE_BASE = "https://www.tiktok.com/@"

# Honest header set: a single browser User-Agent string. Proven live
# sufficient (no Referer, no Cookie, no Authorization needed).
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
}

# Web-client base params, copied from gallery-dl's
# TiktokPaginationRequest._build_api_request_url (1.28.3): they
# identify the public web client, not a session. device_id and
# verifyFp are freshly random per request (gallery-dl regenerates
# its device id the same way); nothing here persists across calls.
def _base_params() -> dict:
    return {
        "aid": "1988",
        "app_language": "en",
        "app_name": "tiktok_web",
        "browser_language": "en-US",
        "browser_name": "Mozilla",
        "browser_online": "true",
        "browser_platform": "Win32",
        "browser_version": "5.0 (Windows)",
        "channel": "tiktok_web",
        "cookie_enabled": "true",
        "device_id": str(random.randint(
            7_250_000_000_000_000_000, 7_325_099_899_999_994_577)),
        "device_platform": "web_pc",
        "focus_state": "true",
        "from_page": "user",
        "history_len": "2",
        "is_fullscreen": "false",
        "is_page_visible": "true",
        "language": "en",
        "os": "windows",
        "priority_region": "",
        "referer": "",
        "region": "US",
        "screen_height": "1080",
        "screen_width": "1920",
        "tz_name": "UTC",
        "verifyFp": "verify_" + "".join(random.choices(
            "0123456789abcdef", k=7)),
        "webcast_language": "en",
    }

# Stories per API page (gallery-dl asks for 5) and per-handle cap
# per sweep pass (public story APIs report a ~20-item ceiling).
PAGE_SIZE = 5
DEFAULT_MAX_STORIES_PER_HANDLE = 20

# SOP pacing (task 7): >= 2s between requests to the same host.
# The API host is www.tiktok.com — the SAME host the yt-dlp clip
# adapter polls and the comments adapter polls, so the per-host
# clock is shared with both: three adapters must never hit
# tiktok.com back-to-back.
# Dual import context: under `python -m mittified_monitor` the
# slices/ dir is on sys.path (package form works); slice tests run
# with the slice dir itself on sys.path (bare form works).
try:
    from s02_sweep.tiktok import _HOST_LAST_FETCH as _SHARED_HOST_CLOCK
    from s02_sweep.tiktok import handles_from_config
except ImportError:  # noqa: E402
    from tiktok import _HOST_LAST_FETCH as _SHARED_HOST_CLOCK  # noqa: E402
    from tiktok import handles_from_config  # noqa: E402
TIKTOK_HOST = "www.tiktok.com"

_REHYDRATION_RE = re.compile(
    r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" '
    r'type="application/json">(.*?)</script>', re.S)


def _iso_from_timestamp(timestamp) -> str | None:
    """Unix seconds -> ISO-8601 UTC string, else None."""
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return None
    if ts <= 0:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(
        timespec="seconds")


def _iso_from_ms(timestamp_ms) -> str | None:
    """Unix milliseconds -> ISO-8601 UTC string, else None."""
    try:
        ms = int(timestamp_ms)
    except (TypeError, ValueError):
        return None
    if ms <= 0:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat(
        timespec="seconds")


def profile_info(html: str) -> tuple[str, int | None]:
    """Public profile HTML -> ``(author_id, user_story_status)``.

    Parses the ``__UNIVERSAL_DATA_FOR_REHYDRATION__`` blob's
    ``webapp.user-detail.userInfo.user`` node. ``author_id`` is the
    numeric user id the story endpoint wants; ``user_story_status``
    is TikTok's own flag (1 = an active story is up, 0 = none,
    None = flag absent/unparseable — the caller then asks the API
    rather than assuming). Returns ``("", None)`` when the blob or
    the user node cannot be parsed (the caller treats that as a
    per-handle failure, never as "no story").
    """
    if not html:
        return "", None
    match = _REHYDRATION_RE.search(html)
    if not match:
        return "", None
    try:
        data = json.loads(match.group(1))
        user = (data["__DEFAULT_SCOPE__"]["webapp.user-detail"]
                ["userInfo"]["user"])
    except (ValueError, KeyError, TypeError):
        return "", None
    if not isinstance(user, dict):
        return "", None
    author_id = str(user.get("id") or "").strip()
    status = user.get("UserStoryStatus")
    try:
        status = int(status) if status is not None else None
    except (TypeError, ValueError):
        status = None
    return author_id, status


def storyitem_to_packet(item: dict, handle: str, author_id: str = "",
                        now: str | None = None) -> AssetPacket | None:
    """One story/item_list item dict -> AssetPacket (None when unusable).

    ``text`` is the verbatim public caption (``desc`` — empty for
    most stories, which is fine: a captionless story is still a
    story). The story's own creation time goes in
    ``metrics["published"]`` and its expiry in ``metrics["expires_at"]``
    — the item's own ``story.ExpiredAt`` (ms) when present, else
    published + 24h (the story lifetime; verified live: ExpiredAt =
    createTime + 86400s exactly). An item whose author id does not
    match the requested author is dropped (the endpoint is keyed by
    authorId, so this is the guard against cross-author garbage).
    Photo stories (``imagePost`` instead of ``video``) map with
    ``is_video=False`` and no duration.
    """
    if not isinstance(item, dict):
        return None
    story_id = str(item.get("id") or "").strip()
    if not story_id:
        return None
    author = item.get("author") or {}
    if not isinstance(author, dict):
        author = {}
    if author_id and str(author.get("id") or "") != str(author_id):
        return None
    unique_id = str(author.get("uniqueId") or "").strip() or handle
    published = _iso_from_timestamp(item.get("createTime"))
    if not published:
        return None
    story = item.get("story") or {}
    expires_at = (_iso_from_ms(story.get("ExpiredAt"))
                  if isinstance(story, dict) else None)
    if not expires_at:
        try:
            expires_at = (datetime.fromisoformat(published)
                          + timedelta(hours=24)).isoformat()
        except ValueError:
            expires_at = ""
    stats = item.get("stats") or {}
    if not isinstance(stats, dict):
        stats = {}
    video = item.get("video") or {}
    if not isinstance(video, dict):
        video = {}
    music = item.get("music") or {}
    if not isinstance(music, dict):
        music = {}
    metrics: dict = {
        "published": published,
        "expires_at": expires_at,
        "story_id": story_id,
        "author_nickname": author.get("nickname") or "",
        "is_video": "imagePost" not in item,
    }
    for key, field in (("view_count", "playCount"),
                       ("like_count", "diggCount"),
                       ("comment_count", "commentCount"),
                       ("share_count", "shareCount"),
                       ("collect_count", "collectCount")):
        value = stats.get(field)
        if isinstance(value, (int, float)):
            metrics[key] = value
    duration = video.get("duration")
    if isinstance(duration, (int, float)):
        metrics["duration"] = duration
    if music.get("title"):
        metrics["music_title"] = str(music.get("title"))
    return AssetPacket(
        packet_id=f"tiktok-story-{story_id}",
        source_url=(f"https://www.tiktok.com/@{unique_id}"
                    f"/video/{story_id}"),
        captured_at=now or utcnow(),
        creator_handle=f"@{unique_id}",
        platform="tiktok",
        kind="story",
        text=str(item.get("desc") or ""),
        metrics=metrics,
    )


def stories_from_config(cfg) -> bool:
    """``True`` unless ``[tiktok] stories_enabled`` says otherwise."""
    try:
        raw = cfg.get("tiktok", "stories_enabled",
                      fallback="") if cfg else ""
    except Exception:
        raw = ""
    if not str(raw).strip():
        return True
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


def _default_opener(request: urllib.request.Request) -> bytes:
    """Real fetch: plain stdlib urllib GET, return the raw body bytes.

    Raises RuntimeError on transport failure so the caller records a
    per-handle failure (circuit-breaker semantics, task 9). No cookie
    jar, no auth — urllib sends no Cookie header unless one is
    explicitly added, and none is.
    """
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"tiktok stories: request answered HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"tiktok stories: request unreachable: {exc}") from exc


class TikTokStoriesAdapter:
    """Poll public TikTok profiles' active stories via the public web
    story API.

    ``surface`` is ``"tiktok"`` (already in the sweep SURFACES list);
    ``feed_url`` is the runner dedupe key "tiktok-stories" so this
    adapter and the clip/comments adapters can run in the same pass.
    ``handles`` is the roster (same list as the clip adapter).
    ``opener`` is injectable (``Request -> raw body bytes``) and
    ``sleep`` is injectable so tests run entirely offline;
    ``min_interval_s`` enforces SOP pacing (>= 2s per host).

    Per handle: fetch the public profile page (author id + the
    UserStoryStatus presence flag), skip the API call entirely when
    the flag is 0 (TikTok's own "no story up" signal — verified live
    to agree with an empty TotalCount=0 API answer), else fetch
    story/item_list pages until HasMoreAfter is false or the
    per-handle cap is reached. Per-handle failures are skipped and
    counted in ``self.skipped_handles``; handles with simply no
    active story land in ``self.no_story_handles`` (a clean zero,
    NOT a failure). If EVERY handle fails the poll raises so the
    runner records the surface as failed.
    """

    surface = "tiktok"
    # Runner ordering (sweep.py): stories adapters always run first
    # as a block (ephemeral, 24h) — the priority sort keys on this.
    stories_first = True
    feed_url = "tiktok-stories"

    def __init__(self, handles=None, max_stories_per_handle: int = 20,
                 opener=None, sleep=None, min_interval_s: float = 2.0):
        self.handles = [h.lstrip("@") for h in (handles or [])
                        if h and h.strip()]
        self.max_stories_per_handle = max(
            1, int(max_stories_per_handle))
        self._opener = opener or _default_opener
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        self._last_fetch = 0.0
        self.skipped_handles: list[str] = []
        self.no_story_handles: list[str] = []
        self.last_errors: list[str] = []

    def _pace(self) -> None:
        # Instance clock AND the shared per-host clock (same pattern
        # as tiktok.py / tiktok_comments.py): the clip, comments and
        # stories adapters share www.tiktok.com and must never fire
        # back-to-back.
        now = time.monotonic()
        wait = 0.0
        elapsed = now - self._last_fetch
        if elapsed < self._min_interval_s:
            wait = max(wait, self._min_interval_s - elapsed)
        host_elapsed = now - _SHARED_HOST_CLOCK.get(TIKTOK_HOST, 0.0)
        if host_elapsed < self._min_interval_s:
            wait = max(wait, self._min_interval_s - host_elapsed)
        if wait > 0:
            self._sleep(wait)
        self._last_fetch = time.monotonic()
        _SHARED_HOST_CLOCK[TIKTOK_HOST] = self._last_fetch

    def _get(self, url: str) -> bytes:
        request = urllib.request.Request(url, headers=dict(HEADERS))
        self._pace()
        return self._opener(request)

    def _fetch_profile(self, handle: str) -> tuple[str, int | None]:
        """Public profile page -> (author_id, user_story_status).

        Raises RuntimeError when the page cannot be fetched or the
        author id cannot be parsed (per-handle failure).
        """
        raw = self._get(PROFILE_BASE + handle)
        author_id, status = profile_info(raw.decode("utf-8", "replace"))
        if not author_id:
            raise RuntimeError(
                f"tiktok stories: @{handle} profile has no parseable "
                "author id (rehydration blob missing/unparseable)")
        return author_id, status

    def _fetch_story_page(self, author_id: str, cursor: int) -> dict:
        """One story/item_list page -> parsed JSON envelope."""
        params = _base_params()
        params.update({
            "authorId": str(author_id),
            "loadBackward": "false",
            "count": str(PAGE_SIZE),
            "cursor": str(cursor),
        })
        url = API_BASE + "?" + urllib.parse.urlencode(params)
        raw = self._get(url)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise RuntimeError(
                "tiktok stories: story API returned unparseable JSON: "
                f"{exc}") from exc
        if not isinstance(data, dict):
            raise RuntimeError(
                "tiktok stories: story API returned no JSON object")
        if data.get("status_code") not in (0, None):
            raise RuntimeError(
                f"tiktok stories: author {author_id} API status "
                f"{data.get('status_code')}: "
                f"{data.get('status_msg', '')}")
        return data

    def fetch_handle_stories(self, handle: str,
                             now: str | None = None) -> list[AssetPacket]:
        """All active stories for one handle (profile + API pages).

        Raises RuntimeError on a per-handle failure (profile
        unparseable, API transport/status error). Returns [] when the
        handle simply has no active story (flag 0, or an empty
        TotalCount=0 answer).
        """
        now = now or utcnow()
        author_id, status = self._fetch_profile(handle)
        if status == 0:
            self.no_story_handles.append(handle)
            return []
        packets: list[AssetPacket] = []
        seen: set[str] = set()
        cursor = 0
        while len(packets) < self.max_stories_per_handle:
            data = self._fetch_story_page(author_id, cursor)
            items = data.get("itemList") or []
            if not isinstance(items, list):
                items = []
            for item in items:
                if len(packets) >= self.max_stories_per_handle:
                    break
                packet = storyitem_to_packet(item, handle,
                                             author_id=author_id, now=now)
                if packet is None or packet.packet_id in seen:
                    continue
                seen.add(packet.packet_id)
                packets.append(packet)
            if not data.get("HasMoreAfter"):
                break
            try:
                next_cursor = int(data.get("MaxCursor") or 0)
            except (TypeError, ValueError):
                break
            if next_cursor == cursor or next_cursor <= 0:
                break
            cursor = next_cursor
        if not packets and status == 0:
            self.no_story_handles.append(handle)
        return packets

    def poll(self, ctx) -> list[AssetPacket]:
        """SurfaceAdapter protocol: one bounded pass over the handles."""
        now = ctx.now or utcnow() if ctx is not None else utcnow()
        self.skipped_handles = []
        self.no_story_handles = []
        self.last_errors = []
        packets: list[AssetPacket] = []
        for handle in self.handles:
            try:
                packets.extend(self.fetch_handle_stories(handle, now=now))
            except Exception as exc:
                self.skipped_handles.append(handle)
                self.last_errors.append(
                    f"{handle}: {type(exc).__name__}: {exc}")
                continue
        if self.handles and not packets and self.skipped_handles \
                and len(self.skipped_handles) == len(self.handles):
            raise RuntimeError(
                "tiktok stories: all handles failed ("
                + ", ".join(self.skipped_handles) + ") — no bypass "
                "attempted")
        return packets
