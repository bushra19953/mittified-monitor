"""TikTok direct collector (task 13) via yt-dlp — GITHUB-FIRST adoption.

Repo adopted: yt-dlp/yt-dlp — https://github.com/yt-dlp/yt-dlp
Version proven live: 2026.12.06, licence Unlicense (see requirements.txt).
Proven live 2026-12-06, no login, no cookies, no session, no msToken,
no impersonation, no proxy, no stealth: a single public video
(``@duckybhai/video/7522906836534627591``) returned its real caption,
real upload timestamp (2025-07-03), real counts (21.8M views), and
flat profile listings for ``@duckybhai`` and ``@raajabbutt1`` returned
their real recent videos — all with plain unauthenticated requests.

What this adapter does NOT do (hard boundaries, unchanged):
- No ``--cookies`` / cookie file, no username/password, no session
  token of any kind. The yt-dlp options below contain no auth at all.
- No impersonation: the ``curl_cffi`` impersonation dependency is
  deliberately NOT installed, even though yt-dlp warns it is missing.
  If TikTok ever requires impersonation to answer, that is a boundary
  failure to report — never a dependency to add.
- No proxy, no anti-detect, no ban evasion. A video that needs login
  (private account, age-gated, region-blocked) is skipped, never
  worked around; a listing that fails with a login-wall signal raises
  so the sweep marks the surface failed (circuit-breaker semantics,
  task 9) instead of retrying into a flag.
- Metadata only: ``skip_download=True`` everywhere. No video bytes
  are ever downloaded; packets carry the public caption, the canonical
  video URL, the real upload timestamp, and the public counts.

Candidates evaluated and rejected (evidence in the 2026-12-06 report):
- davidteather/TikTok-Api — needs a hand-harvested ``msToken`` session
  cookie (Playwright browser + rotating token) -> EXCLUDED.
- Apify ``harshmaur/tiktok-scraper`` — paid per result + Apify account
  token -> EXCLUDED ($0 rule).
- fetcher.sh TikTok API — paid per call -> EXCLUDED ($0 rule).
- npm ``tiktok-video-scraper`` — malicious-code advisory MAL-2026-18268
  -> EXCLUDED.
- tikwm.com public API — answers with a Cloudflare challenge page
  ("Just a moment...") to plain requests -> EXCLUDED (challenge-solving
  would be ban evasion); kept out of the code entirely.
- Leeds Harvester TikTok scrapers — its own README says "Public access
  limited, not verified live-working" -> not adopted.

Handles: read from ``[tiktok] handles`` in config.ini when present;
otherwise the verified defaults below. A handle is added only after
its public profile is verified from a public source — never a private
account, never a guessed handle.

Trust store (DEFECT A, 2026-12-06): in the Hatch sandbox the egress
MITMs TLS with a rotating CA carried in the platform bundle
(``SSL_CERT_FILE``). yt-dlp's Requests handler trusts certifi ONLY
and ignores that bundle, so the profile leg fails with
CERTIFICATE_VERIFY_FAILED after every CA rotation while the stdlib
urllib comments leg keeps working. The adapter therefore passes
yt-dlp's ``no-certifi`` compat option whenever an env CA bundle is
present, switching yt-dlp to the system default certs (which honour
the env bundle). Verification stays fully on; on Windows, where no
env bundle exists, the option is not passed and nothing changes.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone

from mittified_monitor.core.models import AssetPacket, utcnow

# Verified live 2026-12-06 from tiktok.com search results:
# @duckybhai — Ducky Bhai, 2.4M followers, 124 videos.
# @raajabbutt1 — Rajab Butt, 890k followers.
DEFAULT_HANDLES = ("duckybhai", "raajabbutt1")

# Default per-handle video cap per sweep pass (runner caps the surface
# again at max_items_per_surface; this keeps the per-video metadata
# calls bounded: 1 listing + N video calls per handle).
DEFAULT_PER_HANDLE = 10

# SOP pacing (task 7): >= 2s between requests to the same host.
TIKTOK_HOST = "www.tiktok.com"
_HOST_LAST_FETCH: dict[str, float] = {}

# Substrings in a yt-dlp failure that mean "TikTok wants auth / thinks
# we are a bot". Any of these -> raise as a login-wall/blocked failure,
# never retry, never reach for cookies or impersonation.
_LOGIN_WALL_MARKERS = (
    "login",
    "log in",
    "sign in",
    "mstoken",
    "ms_token",
    "cookie",
    "captcha",
    "challenge",
    "http error 403",
    "http error 401",
    "forbidden",
    "unable to download webpage",
    "empty response",
)


def handles_from_config(cfg) -> list[str]:
    """Handles from ``[tiktok] handles`` (comma-separated), else defaults.

    ``cfg`` is a configparser object (or None). Unknown/empty values fall
    back to the verified defaults; a leading "@" is stripped.
    """
    raw = ""
    try:
        raw = cfg.get("tiktok", "handles", fallback="") if cfg else ""
    except Exception:
        raw = ""
    handles = [h.strip().lstrip("@") for h in (raw or "").split(",")]
    handles = [h for h in handles if h]
    return handles or list(DEFAULT_HANDLES)


def is_login_wall_error(exc: BaseException) -> bool:
    """True when a yt-dlp failure smells like auth / bot-blocking."""
    msg = str(exc).lower()
    return any(marker in msg for marker in _LOGIN_WALL_MARKERS)


# Env CA-bundle variables, in the same order curl_cffi checks them.
# DEFECT A (2026-12-06): the sandbox egress MITMs TLS with a Hatch CA
# that lives in the platform bundle these variables point at — and
# ROTATES it (old CA E8:9F... appended to the venv certifi 07:45 PKT,
# replaced by D9:31... at 08:31 PKT). yt-dlp's default handler is
# Requests (preference +100 over Urllib 0 and CurlCFFI -100), and its
# Requests/Urllib handlers build their SSL context from certifi ONLY
# (``ssl_load_certs`` loads ``certifi.where()`` and ignores
# SSL_CERT_FILE / REQUESTS_CA_BUNDLE / the system store entirely) —
# so after a rotation the profile leg fails with
# CERTIFICATE_VERIFY_FAILED while the comments leg (stdlib urllib,
# which honours SSL_CERT_FILE) keeps working. Proven live 2026-12-06
# ~08:50 PKT: adapter path failed, urllib + curl_cffi 200 on the same
# URL in the same environment.
_ENV_CA_BUNDLE_VARS = ("SSL_CERT_FILE", "CURL_CA_BUNDLE",
                       "REQUESTS_CA_BUNDLE")


def _system_ca_bundle_path() -> str | None:
    """Path of the platform CA bundle when one is configured, else None.

    Sandbox-only: the Hatch egress sets SSL_CERT_FILE to a bundle it
    maintains (and rotates). On Zubair's Windows no such variable
    exists and this returns None, so yt-dlp keeps its default certifi
    trust store there — byte-identical behaviour.
    """
    for var in _ENV_CA_BUNDLE_VARS:
        path = os.environ.get(var)
        if path and os.path.isfile(path):
            return path
    return None


def _ytdlp_extra_opts() -> dict:
    """Extra yt-dlp options for this environment (empty on Windows).

    With an env CA bundle present, pass yt-dlp's ``no-certifi``
    compat option: it flips the Requests/Urllib handlers from
    certifi-only trust to the system default certs
    (``load_default_certs`` honours SSL_CERT_FILE, so the bundle the
    platform rotates is what gets trusted). Verification stays fully
    ON — this only changes WHICH trust store is used, never disables
    it. No ``nocheckcertificate`` anywhere, ever.
    """
    if _system_ca_bundle_path() is not None:
        return {"compat_opts": {"no-certifi"}}
    return {}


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


def video_info_to_packet(info: dict, now: str | None = None) -> AssetPacket | None:
    """One yt-dlp video info dict -> AssetPacket (None when unusable).

    ``text`` is the full public caption (``description``), falling back
    to the title. The video's real upload time goes in
    ``metrics["published"]`` (the per-source filter law: fetch date is
    never a posted date — ``captured_at`` is the sweep time, ``published``
    is the video's own timestamp). Counts are public engagement numbers.
    """
    if not isinstance(info, dict):
        return None
    video_id = str(info.get("id") or "").strip()
    uploader = str(info.get("uploader") or "").strip()
    if not video_id or not uploader:
        return None
    url = (info.get("webpage_url")
           or f"https://www.tiktok.com/@{uploader}/video/{video_id}")
    description = (info.get("description") or "").strip()
    title = (info.get("title") or "").strip()
    text = description or title
    if not text:
        return None
    published = _iso_from_timestamp(info.get("timestamp"))
    metrics: dict = {"published": published}
    for key in ("view_count", "like_count", "comment_count",
                "duration", "uploader_id"):
        value = info.get(key)
        if value is not None:
            metrics[key] = value
    return AssetPacket(
        packet_id=f"tiktok-{video_id}",
        source_url=url,
        captured_at=now or utcnow(),
        creator_handle=f"@{uploader}",
        platform="tiktok",
        kind="clip",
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
            "tiktok: yt-dlp is not installed — pip install yt-dlp "
            "(see requirements.txt)") from exc
    return yt_dlp.YoutubeDL(opts)


class TikTokAdapter:
    """Poll public TikTok profiles via yt-dlp metadata extraction.

    ``surface`` is ``"tiktok"`` (already in the sweep SURFACES list).
    One adapter instance covers all configured handles. ``ytdlp_factory``
    is injectable (``opts -> context manager with extract_info``) so
    tests run entirely offline; ``sleep`` is injectable for the same
    reason. Per-video failures (private / age-gated / deleted) are
    skipped and counted in ``self.skipped``; a whole-profile listing
    failure raises so the runner records the surface as failed.
    """

    surface = "tiktok"

    def __init__(self, handles=None, per_handle: int = DEFAULT_PER_HANDLE,
                 ytdlp_factory=None, sleep=None,
                 min_interval_s: float = 2.0):
        self.handles = list(handles) if handles else list(DEFAULT_HANDLES)
        self.per_handle = max(1, int(per_handle))
        self._ytdlp_factory = ytdlp_factory or _default_ytdlp_factory
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        self._last_fetch = 0.0
        self.skipped = 0  # per-video items dropped (gated/deleted/empty)

    def _pace(self) -> None:
        # Instance clock AND the shared per-host clock (same pattern as
        # rss.py): two adapters must never hit tiktok.com back-to-back.
        now = time.monotonic()
        wait = 0.0
        elapsed = now - self._last_fetch
        if elapsed < self._min_interval_s:
            wait = max(wait, self._min_interval_s - elapsed)
        host_elapsed = now - _HOST_LAST_FETCH.get(TIKTOK_HOST, 0.0)
        if host_elapsed < self._min_interval_s:
            wait = max(wait, self._min_interval_s - host_elapsed)
        if wait > 0:
            self._sleep(wait)
        self._last_fetch = time.monotonic()
        _HOST_LAST_FETCH[TIKTOK_HOST] = self._last_fetch

    def _list_profile(self, handle: str) -> list[dict]:
        """Flat listing of a profile's recent videos (id/title/url only).

        Raises RuntimeError on failure; a login-wall-flavoured failure
        says so explicitly so the surface is recorded as blocked, not
        as a transient error worth retrying.
        """
        opts = {
            "skip_download": True,
            "quiet": True,
            "no_warnings": True,
            "extract_flat": "in_playlist",
            "playlistend": self.per_handle,
        }
        opts.update(_ytdlp_extra_opts())
        url = f"https://www.tiktok.com/@{handle}"
        self._pace()
        try:
            with self._ytdlp_factory(opts) as ydl:
                result = ydl.extract_info(url, download=False)
        except Exception as exc:
            if is_login_wall_error(exc):
                raise RuntimeError(
                    f"tiktok: profile @{handle} listing blocked "
                    f"(login wall / auth required): {exc} — no bypass "
                    "attempted") from exc
            raise RuntimeError(
                f"tiktok: profile @{handle} listing failed: {exc}") from exc
        if not isinstance(result, dict):
            raise RuntimeError(
                f"tiktok: profile @{handle} listing returned no data")
        entries = result.get("entries") or []
        return [e for e in entries if isinstance(e, dict)]

    def _fetch_video(self, url: str) -> dict | None:
        """Full metadata for one video URL (None when it cannot be read).

        Per-video failures are expected (gated/deleted/private videos)
        and are skipped, never retried with auth.
        """
        opts = {
            "skip_download": True,
            "quiet": True,
            "no_warnings": True,
        }
        opts.update(_ytdlp_extra_opts())
        self._pace()
        try:
            with self._ytdlp_factory(opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception:
            self.skipped += 1
            return None
        return info if isinstance(info, dict) else None

    def poll(self, ctx) -> list[AssetPacket]:
        """SurfaceAdapter protocol: one bounded pass over the handles."""
        now = ctx.now or utcnow() if ctx is not None else utcnow()
        packets: list[AssetPacket] = []
        for handle in self.handles:
            entries = self._list_profile(handle)
            for entry in entries:
                url = (entry.get("url")
                       or entry.get("webpage_url")
                       or "")
                if not url:
                    self.skipped += 1
                    continue
                info = self._fetch_video(url)
                if info is None:
                    continue
                packet = video_info_to_packet(info, now=now)
                if packet is None:
                    self.skipped += 1
                    continue
                packets.append(packet)
        return packets
