"""YouTube comments collector (SOP tasks 49/51/78 — comment layer) via yt-dlp.

GITHUB-FIRST adoption, same pattern as :mod:`tiktok`: yt-dlp/yt-dlp
(https://github.com/yt-dlp/yt-dlp), version 2026.12.06, licence
Unlicense (see requirements.txt).

Proven live 2026-12-06, no login, no cookies, no session, no API key:
a single public Khabri 2.0 video (``tpoiZdayr_0``) returned its real
newest comments (real commenter handles, real text, real timestamps)
with plain unauthenticated requests — ``getcomments`` + the YouTube
extractor args ``comment_sort=new`` / ``max_comments``.

What this adapter does NOT do (hard boundaries, unchanged):
- No ``--cookies`` / cookie file, no username/password, no session
  token of any kind. The yt-dlp options below contain no auth at all.
- No impersonation: the ``curl_cffi`` impersonation dependency is
  deliberately NOT installed, even though yt-dlp warns it is missing.
  If YouTube ever requires impersonation to answer, that is a boundary
  failure to report — never a dependency to add.
- No proxy, no anti-detect, no ban evasion. A video whose comments
  are disabled returns no comments and is counted, never worked
  around; a bot-challenge / CAPTCHA / login-wall failure raises so
  the sweep marks the surface failed (circuit-breaker semantics,
  task 9) instead of retrying into a flag.
- Metadata only: ``skip_download=True`` everywhere. No video bytes
  are ever downloaded; packets carry public comment text, the video
  URL with the comment id (``&lc=``), the commenter's public handle,
  the comment's real publish timestamp, and its public like count.

Volume bounds (sweep budget, task 13):
- At most ``max_comments_per_video`` newest comments per video
  (default 50 — SOP task 78's first-50 gap mining, one page).
- At most ``max_videos`` videos per poll (default 30 — the live
  store's whole YouTube set).
- Pacing >= 2s per host (task 7), shared per-host clock with any
  other adapter hitting youtube.com.

Video IDs come from the packets already in the store
(:func:`video_ids_from_store`, read-only) or from an explicit list
the coordinator passes. The adapter never invents a video id.

Fallback, already built and NOT rebuilt here:
``slices/s06_comments/youtube_api.py`` — the official YouTube Data
API v3 route (``commentThreads.list`` = 1 quota unit/call, 10,000
units/day default, $0). Its key slot is empty; if yt-dlp is ever
blocked live, that adapter is the unblocker and the key is the ask.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone

from mittified_monitor.core.models import AssetPacket, utcnow

# DEFECT A (2026-12-06), same treatment as tiktok.py: the sandbox
# egress MITMs TLS with a rotating Hatch CA carried in the platform
# bundle (SSL_CERT_FILE), which yt-dlp's Requests handler ignores —
# it trusts certifi ONLY. This adapter therefore passes yt-dlp's
# ``no-certifi`` compat option whenever an env CA bundle is present
# (see ``_ytdlp_extra_opts`` in tiktok.py), switching yt-dlp to the
# system default certs. Verification stays fully ON; no
# ``nocheckcertificate`` anywhere, ever. On Windows, where no env
# bundle exists, the option is not passed and nothing changes.
# Dual import context: under `python -m mittified_monitor` the
# slices/ dir is on sys.path (package form works); slice tests run
# with the slice dir itself on sys.path (bare form works).
try:
    from s02_sweep.tiktok import _ytdlp_extra_opts
except ImportError:  # noqa: E402
    from tiktok import _ytdlp_extra_opts  # noqa: E402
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

# SOP task 78: mine the FIRST 50 comments (newest first).
DEFAULT_MAX_COMMENTS_PER_VIDEO = 50
# The live store holds 30 YouTube videos; one poll covers all of them.
DEFAULT_MAX_VIDEOS = 30

# SOP pacing (task 7): >= 2s between requests to the same host.
YOUTUBE_HOST = "www.youtube.com"
_HOST_LAST_FETCH: dict[str, float] = {}

# Substrings in a yt-dlp failure that mean "YouTube wants auth / thinks
# we are a bot". Any of these -> raise as a blocked failure, never
# retry, never reach for cookies or impersonation. "Comments are turned
# off" is deliberately NOT here: disabled comments are a normal
# per-video outcome, counted in ``videos_no_comments``.
_LOGIN_WALL_MARKERS = (
    "login",
    "log in",
    "sign in",
    "sign-in to confirm",
    "confirm you're not a bot",
    "not a bot",
    "captcha",
    "challenge",
    "cookie",
    "http error 403",
    "http error 401",
    "http error 429",
    "too many requests",
    "forbidden",
    "unable to download webpage",
    "empty response",
)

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


def video_ids_from_store(data_dir: str, now: str | None = None,
                         window_hours: int = DEFAULT_COMMENTS_WINDOW_HOURS,
                         max_items: int | None = None) -> list[str]:
    """Video ids of the YouTube packets already in the store, read-only.

    Reads ``packets.jsonl`` in ``data_dir`` and returns each distinct
    YouTube video id. A missing/unreadable store returns [] — the
    caller decides what that means, the adapter never invents ids.
    Non-YouTube packets and unparseable URLs are skipped silently.

    ``now=None`` (default) is the legacy behaviour: every video id in
    first-seen order, uncapped. Pass the sweep time as ``now`` to get
    the fresh-only selection (2026-12-09 fix, same grind as Reddit:
    the store now holds 190 videos but the poll took the 30 OLDEST
    every sweep, so the newest videos were never attempted): only
    videos captured within ``window_hours`` of ``now`` are returned,
    newest first, capped at ``max_items`` — see freshness.py. Rows
    without a parseable ``captured_at`` are excluded when filtering.
    The cap applies after dedupe in both modes.
    """
    path = os.path.join(data_dir, "packets.jsonl")
    rows: list[dict] = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                rows.append(record)
    except OSError:
        return []
    if now is not None:
        rows = fresh_rows(rows, now, window_hours=window_hours)
    ids: list[str] = []
    seen: set[str] = set()
    for record in rows:
        if record.get("platform") != "youtube":
            continue
        try:
            video_id = video_id_from_url(
                str(record.get("source_url") or ""))
        except ValueError:
            continue
        if video_id not in seen:
            seen.add(video_id)
            ids.append(video_id)
            if max_items is not None and len(ids) >= max(0, int(max_items)):
                break
    return ids


def is_login_wall_error(exc: BaseException) -> bool:
    """True when a yt-dlp failure smells like auth / bot-blocking."""
    msg = str(exc).lower()
    return any(marker in msg for marker in _LOGIN_WALL_MARKERS)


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


def comment_to_packet(comment: dict, *, video_id: str,
                      now: str | None = None) -> AssetPacket | None:
    """One yt-dlp comment dict -> AssetPacket (None when unusable).

    ``creator_handle`` is the commenter's public handle (``author``,
    e.g. ``@Abdullah-vg5cv``) — that is what the attribution gate
    (task 17) checks. ``source_url`` is the video URL with the
    comment id (``&lc=<comment id>``), so the comment is directly
    openable. The comment's real publish time goes in
    ``metrics["published"]`` (per-source filter law: fetch date is
    never a posted date — ``captured_at`` is the sweep time).
    Replies (``parent`` != ``"root"``) become their own packets with
    ``metrics["parent_comment_id"]`` set, so the s06 proof-request
    grouping (task 51) can reassemble threads from packets alone.
    """
    if not isinstance(comment, dict):
        return None
    comment_id = str(comment.get("id") or "").strip()
    author = str(comment.get("author") or "").strip()
    text = str(comment.get("text") or "").strip()
    if not comment_id or not author or not text:
        return None
    parent = str(comment.get("parent") or "root").strip()
    metrics: dict = {
        "published": _iso_from_timestamp(comment.get("timestamp")),
        "video_id": video_id,
        "is_reply": parent != "root",
    }
    if parent != "root":
        metrics["parent_comment_id"] = parent
    author_id = str(comment.get("author_id") or "").strip()
    if author_id:
        metrics["author_id"] = author_id
    like_count = comment.get("like_count")
    if like_count is not None:
        metrics["like_count"] = like_count
    return AssetPacket(
        packet_id=f"youtube-comment-{video_id}-{comment_id}",
        source_url=(
            f"https://www.youtube.com/watch?v={video_id}&lc={comment_id}"),
        captured_at=now or utcnow(),
        creator_handle=author,
        platform="youtube",
        kind="comment",
        text=text,
        metrics=metrics,
    )


def _default_ytdlp_factory(opts: dict):
    """Real yt-dlp backend: a YoutubeDL with the given options.

    Imported lazily so this module (and the whole slice) still imports
    on a machine without yt-dlp installed — the adapter then fails loud
    with an install hint instead of breaking the sweep import. No auth
    options are ever added here: no cookiefile, no username/password,
    no impersonation target, no proxy.
    """
    try:
        import yt_dlp
    except ImportError as exc:  # pragma: no cover - missing-dep path
        raise RuntimeError(
            "youtube_comments: yt-dlp is not installed — pip install "
            "yt-dlp (see requirements.txt)") from exc
    return yt_dlp.YoutubeDL(opts)


class YoutubeCommentsAdapter:
    """Fetch newest public comments for known YouTube videos via yt-dlp.

    ``surface`` is ``"youtube"`` (already in the sweep SURFACES list).
    ``video_ids`` is an explicit list; when None the adapter reads the
    ids from the store in ``ctx.data_dir`` (read-only). ``ytdlp_factory``
    is injectable (``opts -> context manager with extract_info``) so
    tests run entirely offline; ``sleep`` is injectable for the same
    reason. Per-video outcomes are counted on the instance:
    ``videos_ok`` (comments found), ``videos_no_comments`` (disabled
    or empty — a normal outcome, never an error), ``videos_failed``
    (fetch error, skipped), ``videos_login_walled`` (per-video
    login-wall / bot-challenge hit, skipped). A login-wall failure
    raises only when it is systematic (at least one video walled and
    none yielded comments) so the runner records the surface as
    failed instead of silently reporting zero packets.
    """

    surface = "youtube"

    def __init__(self, video_ids=None,
                 max_videos: int = DEFAULT_MAX_VIDEOS,
                 max_comments_per_video: int = DEFAULT_MAX_COMMENTS_PER_VIDEO,
                 window_hours: int = DEFAULT_COMMENTS_WINDOW_HOURS,
                 ytdlp_factory=None, sleep=None,
                 min_interval_s: float = 2.0):
        self.video_ids = list(video_ids) if video_ids else None
        self.max_videos = max(1, int(max_videos))
        self.max_comments_per_video = max(1, int(max_comments_per_video))
        # Freshness window for the store read in poll() (2026-12-09):
        # only videos captured within this many hours of the sweep
        # time are attempted, newest first (see freshness.py).
        self.window_hours = max(0, int(window_hours))
        self._ytdlp_factory = ytdlp_factory or _default_ytdlp_factory
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        self._last_fetch = 0.0
        self.skipped = 0  # comments dropped (empty text/author/id)
        self.videos_ok = 0
        self.videos_no_comments = 0
        self.videos_failed = 0
        self.videos_login_walled = 0  # per-video login-wall/bot hits

    def _pace(self) -> None:
        # Instance clock AND the shared per-host clock (same pattern as
        # rss.py / tiktok.py): two adapters must never hit youtube.com
        # back-to-back.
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

    def _fetch_video(self, video_id: str) -> dict | None:
        """Full info (with comments) for one video id.

        Returns None on a per-video failure (counted in
        ``videos_failed``) or a per-video login-wall / bot-challenge
        hit (counted in ``videos_login_walled``). A wall on ONE video
        must not abort the whole pass: the other videos' comments
        still flow, and ``poll`` raises only when the wall is
        systematic (no video yielded comments at all).
        """
        opts = {
            "skip_download": True,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "getcomments": True,
            "extractor_args": {
                "youtube": {
                    "comment_sort": ["new"],
                    "max_comments": [str(self.max_comments_per_video)],
                },
            },
        }
        # DEFECT A: no-certifi when an env CA bundle is present, so
        # yt-dlp trusts the platform bundle (see import note above).
        opts.update(_ytdlp_extra_opts())
        url = f"https://www.youtube.com/watch?v={video_id}"
        self._pace()
        try:
            with self._ytdlp_factory(opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as exc:
            if is_login_wall_error(exc):
                # Per-video wall: skip this video, keep the pass alive.
                self.videos_login_walled += 1
                return None
            self.videos_failed += 1
            return None
        return info if isinstance(info, dict) else None

    def poll(self, ctx) -> list[AssetPacket]:
        """SurfaceAdapter protocol: one bounded pass over the videos.

        A login-wall / bot-challenge on one video skips just that
        video (counted in ``videos_login_walled``). The poll raises
        only when the wall is systematic — at least one video walled
        and none yielded comments — so the runner records the surface
        as failed instead of silently reporting zero packets.
        """
        now = ctx.now or utcnow() if ctx is not None else utcnow()
        data_dir = getattr(ctx, "data_dir", "") if ctx is not None else ""
        video_ids = self.video_ids
        if video_ids is None:
            # Fresh-only store read (2026-12-09): the old call took
            # the 30 OLDEST videos every sweep, so new videos never
            # got their comments attempted.
            video_ids = video_ids_from_store(
                data_dir, now=now, window_hours=self.window_hours,
                max_items=self.max_videos) if data_dir else []
        packets: list[AssetPacket] = []
        for video_id in video_ids[: self.max_videos]:
            info = self._fetch_video(video_id)
            if info is None:
                continue
            comments = info.get("comments") or []
            if not comments:
                self.videos_no_comments += 1
                continue
            self.videos_ok += 1
            for comment in comments[: self.max_comments_per_video]:
                packet = comment_to_packet(
                    comment, video_id=video_id, now=now)
                if packet is None:
                    self.skipped += 1
                    continue
                packets.append(packet)
        if (self.videos_login_walled > 0 and self.videos_ok == 0
                and not packets):
            raise RuntimeError(
                "youtube_comments: systematic login wall / bot "
                f"challenge ({self.videos_login_walled} video(s) "
                "walled, 0 yielded comments) — no bypass attempted")
        return packets
