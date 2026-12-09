"""TikTok COMMENTS collector (tasks 49-54: comment spike phrases,
proof-request grouping, two-way friction) via TikTok's public web
comment-list API — stdlib only, no yt-dlp, no login, no cookies.

WHY NOT yt-dlp (verified live 2026-12-06, this VM):
- yt-dlp 2026.12.06's TikTok extractor has NO comment extraction at
  all: ``tiktok.py`` defines no ``_get_comments`` and never populates
  a ``comments`` field. ``--write-comments`` / ``--get-comments`` are
  silent no-ops for TikTok: three real videos (comment counts 1917,
  5902, 16234 in the live store) all returned ``comments: None``
  with exit 0. The task's premise — "yt-dlp's comment extraction" —
  does not exist for this extractor, so there is nothing to extend.
- The route that DOES work is TikTok's own public web comment API,
  the same endpoint the public tiktok.com video page calls to render
  its comment section: ``GET https://www.tiktok.com/api/comment/
  list/?aweme_id=<video>&count=50&cursor=<n>&os_api=22&
  device_platform=web&aid=1988``. Verified live 2026-12-06 with a
  plain ``urllib`` GET and a single browser User-Agent header — no
  cookies, no session, no msToken, no X-Bogus signature, no Referer
  needed (UA-only also works), no impersonation, no proxy:
  video 7709216332528553217 -> 36 real comments (total 1917),
  video 7668709300671352084 -> 46 (total 5902),
  video 7522906836534627591 -> 49 (total 16234), all with real
  commenter handles, real text, real timestamps and like counts.
  Pagination works: cursor pages return disjoint comment sets
  (page 1: 13, page 2: 15, overlap 0 on a count=20 probe).
- The API does NOT validate ``aweme_id`` strictly (a bogus id "1"
  still returns status 0 with unrelated comments), so the adapter
  only ever feeds it real video IDs taken from the store's own
  TikTok clip packets, AND drops any returned comment whose
  ``aweme_id`` does not equal the requested video id.

What this adapter does NOT do (hard boundaries, unchanged):
- No ``--cookies`` / cookie file, no username/password, no session
  token, no msToken of any kind. The request carries no Cookie or
  Authorization header anywhere (asserted in tests).
- No signature generation (no X-Bogus / secUid signing): the plain
  endpoint answers without it, so none is computed. If TikTok ever
  starts requiring a signature or token to answer, that is a
  boundary failure to report — never a signer to add.
- No proxy, no anti-detect, no ban evasion. A video whose comments
  cannot be read is skipped and counted; if EVERY video fails the
  poll raises so the sweep marks the surface failed
  (circuit-breaker semantics, task 9) instead of retrying into a
  flag.
- Metadata only: no video bytes, no media downloads. Packets carry
  the public comment text, the commenter's public handle, the
  comment's own creation time, and the public like/reply counts.

Packet shape (per the brief): platform="tiktok", kind="comment",
creator_handle = "@<commenter unique_id>", source_url = the video
URL with a ``#comment-<cid>`` fragment (the fragment names the
comment without changing the fetched resource), text = comment
text, metrics carry published/likes/replies/video id/comment id.

Wiring (for the coordinator — this module touches no config file):
- Videos come from the store's existing TikTok clip packets via
  :func:`videos_from_clip_packets` (video id parsed from the clip
  URL, uploader from the clip's creator_handle). No new handle list
  is needed: comments follow the videos the clip sweep already
  collected.
- Suggested config (NOT applied here): ``[tiktok]
  comments_per_video = 50`` and a ``comments_enabled`` flag; the
  coordinator adds the keys to config.py DEFAULTS + data_live/
  config.ini and constructs the adapter in the sweep wiring.
- The adapter's ``surface`` is "tiktok" and its runner dedupe key
  is ``feed_url = "tiktok-comments"`` so a sweep pass can run the
  clip adapter AND this adapter side by side (the runner skips a
  second adapter whose (surface, source) key repeats).
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from mittified_monitor.core.models import AssetPacket, utcnow

# TikTok's public web app id (the same aid the public website uses).
# os_api/device_platform are the web-client markers the endpoint
# expects; they identify the public web client, not a session.
API_BASE = "https://www.tiktok.com/api/comment/list/"
API_PARAMS = {
    "os_api": "22",
    "device_platform": "web",
    "aid": "1988",
}

# Honest header set: a single browser User-Agent string. Proven live
# sufficient (no Referer, no Cookie, no Authorization needed).
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
}

# Max comments requested per API page (the endpoint honours up to 50;
# it returns fewer when TikTok filters some server-side — the cap is
# on comments actually collected, not on the request count).
PAGE_SIZE = 50

# Default per-video comment cap per sweep pass (the brief's cap).
DEFAULT_MAX_COMMENTS_PER_VIDEO = 50

# SOP pacing (task 7): >= 2s between requests to the same host.
# The API host is www.tiktok.com — the SAME host the yt-dlp clip
# adapter polls, so the per-host clock is shared with tiktok.py:
# two adapters must never hit tiktok.com back-to-back.
# Dual import context: under `python -m mittified_monitor` the
# slices/ dir is on sys.path (package form works); slice tests run
# with the slice dir itself on sys.path (bare form works).
try:
    from s02_sweep.tiktok import _HOST_LAST_FETCH as _SHARED_HOST_CLOCK
except ImportError:  # noqa: E402
    from tiktok import _HOST_LAST_FETCH as _SHARED_HOST_CLOCK  # noqa: E402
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
TIKTOK_HOST = "www.tiktok.com"

_VIDEO_ID_RE = re.compile(r"/video/(\d+)")


def video_id_from_url(url: str) -> str:
    """TikTok video id from a clip URL, else ""."""
    match = _VIDEO_ID_RE.search(url or "")
    return match.group(1) if match else ""


def videos_from_clip_packets(packets, now: str | None = None,
                             window_hours: int = DEFAULT_COMMENTS_WINDOW_HOURS,
                             max_items: int | None = None) -> list[dict]:
    """TikTok clip packets -> ``[{video_id, uploader, url}]``.

    Only packets with platform "tiktok" and kind "clip" and a
    parseable ``/video/<id>`` URL are used, deduped by video id. The
    uploader is the clip's creator_handle without the "@". These are
    the REAL video ids the comments endpoint is fed — never guessed
    ids (the endpoint answers garbage for a bogus id, so only
    store-verified ids are ever requested).

    ``now=None`` (default) is the legacy behaviour: every clip video
    in first-seen order, uncapped. Pass the sweep time as ``now`` to
    get the fresh-only selection (2026-12-09 fix, same grind as
    Reddit — every sweep re-attempted all 33 stored clips): only
    clips captured within ``window_hours`` of ``now`` are returned,
    newest first, capped at ``max_items`` — see freshness.py. Rows
    without a parseable ``captured_at`` are excluded when filtering.
    The cap applies after dedupe in both modes.
    """
    rows = list(packets or [])
    if now is not None:
        rows = fresh_rows(rows, now, window_hours=window_hours)
    videos: list[dict] = []
    seen: set[str] = set()
    for packet in rows:
        platform = getattr(packet, "platform", None)
        if platform is None and isinstance(packet, dict):
            platform = packet.get("platform")
        kind = getattr(packet, "kind", None)
        if kind is None and isinstance(packet, dict):
            kind = packet.get("kind")
        if platform != "tiktok" or kind != "clip":
            continue
        url = getattr(packet, "source_url", None)
        if url is None and isinstance(packet, dict):
            url = packet.get("source_url")
        video_id = video_id_from_url(str(url or ""))
        if not video_id or video_id in seen:
            continue
        handle = getattr(packet, "creator_handle", None)
        if handle is None and isinstance(packet, dict):
            handle = packet.get("creator_handle")
        seen.add(video_id)
        videos.append({
            "video_id": video_id,
            "uploader": str(handle or "").lstrip("@"),
            "url": str(url or ""),
        })
        if max_items is not None and len(videos) >= max(0, int(max_items)):
            break
    return videos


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


def comment_to_packet(comment: dict, video_id: str, video_url: str,
                      now: str | None = None) -> AssetPacket | None:
    """One API comment dict -> AssetPacket (None when unusable).

    ``text`` is the verbatim public comment text; the comment's own
    creation time goes in ``metrics["published"]`` (per-source filter
    law: fetch date is never a posted date). The commenter is the
    creator_handle — comments are attributed to who wrote them, not
    to the video owner. A comment whose ``aweme_id`` does not match
    the requested video is dropped (the endpoint does not validate
    ids, so this is the guard against cross-video garbage).
    """
    if not isinstance(comment, dict):
        return None
    if str(comment.get("aweme_id") or "") != str(video_id):
        return None
    cid = str(comment.get("cid") or "").strip()
    text = str(comment.get("text") or "").strip()
    user = comment.get("user") or {}
    unique_id = str(user.get("unique_id") or "").strip() if isinstance(
        user, dict) else ""
    if not cid or not text or not unique_id:
        return None
    published = _iso_from_timestamp(comment.get("create_time"))
    metrics: dict = {
        "published": published,
        "video_id": str(video_id),
        "comment_id": cid,
        "author_nickname": (user.get("nickname") or ""
                            if isinstance(user, dict) else ""),
    }
    like_count = comment.get("digg_count")
    if isinstance(like_count, (int, float)):
        metrics["like_count"] = like_count
    reply_count = comment.get("reply_comment_total")
    if isinstance(reply_count, (int, float)):
        metrics["reply_count"] = reply_count
    return AssetPacket(
        packet_id=f"tiktok-comment-{cid}",
        source_url=f"{video_url}#comment-{cid}",
        captured_at=now or utcnow(),
        creator_handle=f"@{unique_id}",
        platform="tiktok",
        kind="comment",
        text=text,
        metrics=metrics,
    )


def comments_from_config(cfg) -> tuple[bool, int]:
    """``(enabled, per_video)`` from ``[tiktok]`` config keys.

    ``comments_enabled`` (default True) and ``comments_per_video``
    (default 50). Missing/invalid values fall back to the defaults;
    a non-positive per-video cap disables comments (returns False).
    """
    enabled = True
    per_video = DEFAULT_MAX_COMMENTS_PER_VIDEO
    try:
        raw_enabled = cfg.get("tiktok", "comments_enabled",
                              fallback="") if cfg else ""
        if str(raw_enabled).strip():
            enabled = str(raw_enabled).strip().lower() in (
                "1", "true", "yes", "on")
        raw_per = cfg.get("tiktok", "comments_per_video",
                          fallback="") if cfg else ""
        if str(raw_per).strip():
            per_video = int(str(raw_per).strip())
    except (ValueError, TypeError):
        per_video = DEFAULT_MAX_COMMENTS_PER_VIDEO
    if per_video <= 0:
        return False, DEFAULT_MAX_COMMENTS_PER_VIDEO
    return enabled, per_video


def _default_opener(request: urllib.request.Request) -> dict:
    """Real fetch: plain stdlib urllib GET, parse the JSON envelope.

    Raises RuntimeError on transport failure or unparseable JSON so
    the caller records a per-video failure (circuit-breaker
    semantics, task 9). No cookie jar, no auth — urllib sends no
    Cookie header unless one is explicitly added, and none is.
    """
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"tiktok comments: API answered HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"tiktok comments: API unreachable: {exc}") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise RuntimeError(
            f"tiktok comments: API returned unparseable JSON: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise RuntimeError("tiktok comments: API returned no JSON object")
    return data


class TikTokCommentsAdapter:
    """Poll real TikTok comments for videos already in the store.

    ``surface`` is ``"tiktok"`` (already in the sweep SURFACES list);
    ``feed_url`` is the runner dedupe key "tiktok-comments" so this
    adapter and the clip adapter can run in the same pass. ``videos``
    is a list of ``{video_id, uploader, url}`` dicts (see
    :func:`videos_from_clip_packets`). ``opener`` is injectable
    (``Request -> parsed JSON dict``) and ``sleep`` is injectable so
    tests run entirely offline; ``min_interval_s`` enforces SOP
    pacing (>= 2s per host). Per-video failures are skipped and
    counted in ``self.skipped_videos``; if EVERY video fails the
    poll raises so the runner records the surface as failed.
    """

    surface = "tiktok"
    feed_url = "tiktok-comments"

    def __init__(self, videos=None, max_comments_per_video: int = 50,
                 max_videos: int = DEFAULT_COMMENTS_MAX_ITEMS,
                 opener=None, sleep=None, min_interval_s: float = 2.0):
        self.videos = [dict(v) for v in (videos or [])
                       if v.get("video_id")]
        self.max_comments_per_video = max(1, int(max_comments_per_video))
        # Per-sweep cap on videos attempted (2026-12-09): the old
        # code polled every video in the list, so the set grew
        # without bound as the store grew. Selection is fresh-only
        # (see videos_from_clip_packets); this slice is the final
        # guard in poll().
        self.max_videos = max(1, int(max_videos))
        self._opener = opener or _default_opener
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        self._last_fetch = 0.0
        self.skipped_videos: list[str] = []
        self.last_errors: list[str] = []

    def _pace(self) -> None:
        # Instance clock AND the shared per-host clock (same pattern
        # as tiktok.py / rss.py): the clip adapter and this adapter
        # share www.tiktok.com and must never fire back-to-back.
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

    def _fetch_page(self, video_id: str, cursor: int) -> dict:
        """One comment-list page -> parsed JSON envelope."""
        params = dict(API_PARAMS)
        params.update({
            "aweme_id": str(video_id),
            "count": str(PAGE_SIZE),
            "cursor": str(cursor),
        })
        url = API_BASE + "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(url, headers=dict(HEADERS))
        self._pace()
        return self._opener(request)

    def fetch_video_comments(self, video: dict,
                             now: str | None = None) -> list[AssetPacket]:
        """All collected comments for one video (cursor pages to cap).

        Raises RuntimeError on a per-video failure (transport error,
        non-zero API status). An empty first page on a video with
        comments is a quiet [] (comments disabled / filtered).
        """
        now = now or utcnow()
        video_id = str(video["video_id"])
        video_url = str(video.get("url") or "")
        if not video_url:
            video_url = (
                f"https://www.tiktok.com/@{video.get('uploader', '')}"
                f"/video/{video_id}")
        packets: list[AssetPacket] = []
        seen: set[str] = set()
        cursor = 0
        while len(packets) < self.max_comments_per_video:
            data = self._fetch_page(video_id, cursor)
            if data.get("status_code") not in (0, None):
                raise RuntimeError(
                    f"tiktok comments: video {video_id} API status "
                    f"{data.get('status_code')}: "
                    f"{data.get('status_msg', '')}")
            comments = data.get("comments") or []
            if not isinstance(comments, list):
                comments = []
            for comment in comments:
                if len(packets) >= self.max_comments_per_video:
                    break
                packet = comment_to_packet(comment, video_id, video_url,
                                           now=now)
                if packet is None or packet.packet_id in seen:
                    continue
                seen.add(packet.packet_id)
                packets.append(packet)
            if not data.get("has_more"):
                break
            next_cursor = data.get("cursor")
            if next_cursor is None or int(next_cursor) == cursor:
                break
            cursor = int(next_cursor)
        return packets

    def poll(self, ctx) -> list[AssetPacket]:
        """SurfaceAdapter protocol: one bounded pass over the videos."""
        now = ctx.now or utcnow() if ctx is not None else utcnow()
        self.skipped_videos = []
        self.last_errors = []
        packets: list[AssetPacket] = []
        for video in self.videos[: self.max_videos]:
            try:
                packets.extend(
                    self.fetch_video_comments(video, now=now))
            except Exception as exc:
                self.skipped_videos.append(str(video["video_id"]))
                self.last_errors.append(
                    f"{video['video_id']}: {type(exc).__name__}: {exc}")
                continue
        if self.videos and not packets and self.skipped_videos:
            raise RuntimeError(
                "tiktok comments: all videos failed ("
                + ", ".join(self.skipped_videos) + ") — no bypass "
                "attempted")
        return packets
