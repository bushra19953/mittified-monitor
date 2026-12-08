"""Instagram adapter via instaloader (task 13 support).

Collects real public posts from real public Instagram profiles with
NO login, NO session cookie, NO fake account, NO anti-detect, NO proxy
rotation and NO ban evasion — instaloader's anonymous path only.

Repo adopted (GITHUB-FIRST, verified 2026-12-06):
    instaloader/instaloader — MIT licence, ~13.9k stars,
    version 4.16.1 (released 2026-10-26, PyPI). ``pip install instaloader``.
    Anonymous ``Profile.from_username`` + ``get_posts()`` returns public
    profile metadata and recent posts (shortcode, caption, UTC date,
    likes, comment count, video flag). Followers / followees / comments
    need a login in instaloader and are NEVER requested here.

Live proof 2026-12-06 (this VM, anonymous, no login, no 429/401):
    @mittified  public, 33,254 followers — 5 real posts (latest 2026-12-05)
    @duckybhai  public, verified, 3,025,185 followers — 5 real posts
    @soomrosays public, 2,423 followers — 5 real posts
    @khabri2    EXISTS but is_private=True (10 followers) — skipped:
                 private profiles are never collected (boundary), and the
                 handle is NOT the Khabri 2.0 public account.

Evaluated and EXCLUDED (see report):
    instagrapi — needs a logged-in session (private API). Excluded.
    Apify instagram-scraper — paid service after a free trial, needs an
        Apify account/token. Excluded ($0 rule).
    jsonifyco/instagram-scraper — needs a paid cloud-browser API key.
        Excluded.
    drawrowfly/instagram-scraper (instatouch) — stale, needs a session
        cookie for user/hashtag/comment data. Excluded.
    KritishX/leeds-harvester — its own README says its Instagram
        collectors are "Public access limited, not verified live-working".
        Excluded.

Boundaries enforced in code:
    * Private profiles are skipped and recorded (never collected).
    * Login-required / rate-limit / connection errors trip the circuit
      breaker (task 9): the poll stops immediately and later polls in
      the same process return [] — never retry into a flag.
    * No media is downloaded (download_pictures/videos off); only post
      metadata + captions become packets.
    * Pacing: >= ``min_interval_s`` (default 2s, SOP task 7) between
      profile fetches. instaloader issues its own paged requests inside
      one profile fetch; the adapter cannot pace those without
      monkeypatching the library, so the breaker is the guard there.

Wiring: :func:`build_instagram_adapters` reads the ``[mirrors]``
``instagram`` key (comma-separated handles, e.g.
``mittified, duckybhai, soomrosays``) from the plain-text config.
An empty key means "no Instagram handles configured" and builds no
adapter — the same convention as the RSS mirrors. The parent-owned
entry point (``src/mittified_monitor/__main__.py``) calls it; this
module never touches ``data_live/config.ini`` itself.
"""

from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone

from mittified_monitor.core.models import AssetPacket, utcnow

# instaloader is optional for the adapter's tests (fake loaders run
# offline), so the import is guarded — the fail-fast rate controller
# below exists only when the library is installed.
try:
    import instaloader as _instaloader
except ImportError:  # pragma: no cover - installed in practice
    _instaloader = None

# Fail-fast cap for instaloader's rate-limit waits (seconds). A 429
# backoff longer than this is never worth sleeping out inside a sweep:
# the surface is throttled, the adapter trips its circuit breaker, and
# the sweep moves on. instaloader's default RateController sleeps the
# computed wait uncapped (~592s for the 'other' bucket, ~1620s for
# 'iphone' after a bunched burst — proven by computation 2026-12-08),
# and get_json retries 3 attempts, so one throttled profile call
# stalled the 2026-12-08 evening sweep 25+ min at zero CPU (Reddit
# done 12:41 UTC, process killed, still inside the Instagram posts
# adapter). The sweep's 900s budget is checked only BETWEEN adapters,
# so it can never fire mid-poll — this cap is what bounds the poll.
FAIL_FAST_RATE_WAIT_CAP_S = 60.0
# Per-request socket timeout for instaloader (default 300s): a stalled
# TCP read fails in 30s instead of 5 min per attempt.
INSTALOADER_REQUEST_TIMEOUT_S = 30.0


if _instaloader is not None:
    class FailFastRateController(_instaloader.RateController):
        """Rate controller that fails fast instead of sleeping out a throttle.

        Subclasses instaloader.RateController and overrides only
        ``sleep`` — the single choke point for both
        ``handle_429`` and ``wait_before_query``. Waits within the
        cap sleep normally; a longer computed wait raises
        ``TooManyRequestsException`` (matched by name by the
        adapters' circuit-breaker checks, and by
        ``sessions.is_halt_exception`` via the "rate limit (429)"
        text), so the poll ends in seconds instead of stalling
        the sweep for tens of minutes at zero CPU.
        """

        def __init__(self, context,
                     max_wait_s: float = FAIL_FAST_RATE_WAIT_CAP_S):
            super().__init__(context)
            self.max_wait_s = float(max_wait_s)

        def sleep(self, secs: float) -> None:
            if secs > self.max_wait_s:
                raise _instaloader.TooManyRequestsException(
                    "instagram rate limit (429): computed wait "
                    f"{secs:.0f}s exceeds fail-fast cap "
                    f"{self.max_wait_s:.0f}s — session throttled, "
                    "failing fast instead of sleeping")
            super().sleep(secs)
else:  # pragma: no cover - installed in practice
    FailFastRateController = None  # type: ignore[assignment]

# Handles verified public + live-fetchable anonymously on 2026-12-06.
# Kept as the documented default set; the config key is authoritative
# at runtime (build_instagram_adapters) — add a handle here only after
# verifying it is real AND public with a live anonymous probe.
DEFAULT_HANDLES = ("mittified", "duckybhai", "soomrosays")

# instaloader exception class names that mean "Instagram is pushing back
# or wants a login". Matched by NAME so tests can use fakes without the
# library installed, and so a missing/changed library still trips the
# breaker instead of being retried. A plain 429/401 in the message also
# trips it.
_CIRCUIT_EXCEPTION_NAMES = frozenset({
    "LoginRequiredException",
    "TooManyRequestsException",
    "ConnectionException",
    "QueryReturnedBadRequestException",
    "QueryReturnedForbiddenException",
    "QueryReturnedNotFoundException",  # challenge / checkpoint pages
})
_NOT_FOUND_NAMES = frozenset({"ProfileNotExistsException"})


def _packet_id_for(shortcode: str) -> str:
    """Stable id: sha256 (not builtin hash — salted per process, see rss)."""
    digest = hashlib.sha256(
        f"instagram|{shortcode}".encode("utf-8")).hexdigest()
    return f"ig-{int(digest[:12], 16) % 10**10:010d}"


def post_to_packet(post, handle: str, now: str | None = None) -> AssetPacket:
    """One instaloader Post -> AssetPacket (None-safe on caption/date)."""
    now = now or utcnow()
    shortcode = str(getattr(post, "shortcode", "") or "")
    date_utc = getattr(post, "date_utc", None)
    if isinstance(date_utc, datetime):
        posted_at = date_utc.astimezone(timezone.utc).isoformat()
    else:
        posted_at = ""
    caption = getattr(post, "caption", None) or ""
    return AssetPacket(
        packet_id=_packet_id_for(shortcode),
        source_url=f"https://www.instagram.com/p/{shortcode}/",
        captured_at=now,
        creator_handle=f"@{handle.lstrip('@')}",
        platform="instagram",
        kind="post",
        text=caption,
        metrics={
            "shortcode": shortcode,
            "posted_at": posted_at,
            "is_video": bool(getattr(post, "is_video", False)),
            "likes": getattr(post, "likes", None),
            "comments": getattr(post, "comments", None),
        },
    )


class InstaloaderLoader:
    """Thin wrapper over the real instaloader library (lazy import).

    ``profile(username)`` returns an object with ``username``,
    ``is_private`` and ``get_posts()``. Kept separate from the adapter
    so tests can inject a fake loader and run fully offline.
    """

    def __init__(self):
        import instaloader

        # Fail-fast on a throttled session (2026-12-08): the default
        # rate controller sleeps out a 429 backoff uncapped (up to
        # ~27 min) and the default request timeout is 300s per
        # attempt — one throttled profile call stalled a whole sweep.
        # The capped controller raises TooManyRequestsException
        # instead, which the adapter treats as a circuit error.
        self._loader = instaloader.Instaloader(
            download_pictures=False,
            download_videos=False,
            download_video_thumbnails=False,
            save_metadata=False,
            compress_json=False,
            quiet=True,
            request_timeout=INSTALOADER_REQUEST_TIMEOUT_S,
            rate_controller=(
                (lambda ctx: FailFastRateController(ctx))
                if FailFastRateController is not None else None),
        )
        self._module = instaloader

    def profile(self, username: str):
        return self._module.Profile.from_username(
            self._loader.context, username)


class InstaloaderAdapter:
    """Poll public Instagram profiles via instaloader (anonymous only)."""

    surface = "instagram"

    def __init__(self, handles, max_posts_per_handle: int = 10,
                 loader=None, sleep=None, min_interval_s: float = 2.0):
        self.handles = [h.lstrip("@") for h in handles if h and h.strip()]
        self.max_posts_per_handle = max_posts_per_handle
        self._loader = loader  # None -> InstaloaderLoader() on first poll
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        self._last_fetch = 0.0
        # Circuit breaker (task 9): once tripped, poll() is a no-op.
        self.circuit_open = False
        self.circuit_reason = ""
        # Per-poll diagnostics (not packets): what was skipped and why.
        self.skipped_private: list[str] = []
        self.skipped_missing: list[str] = []
        self.last_errors: list[str] = []

    def _pace(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_fetch
        if elapsed < self._min_interval_s:
            self._sleep(self._min_interval_s - elapsed)
        self._last_fetch = time.monotonic()

    @staticmethod
    def _is_circuit_error(exc: Exception) -> bool:
        name = type(exc).__name__
        if name in _CIRCUIT_EXCEPTION_NAMES:
            return True
        msg = str(exc)
        return "429" in msg or "401" in msg or "Login required" in msg

    def poll(self, ctx) -> list[AssetPacket]:
        """SurfaceAdapter protocol: collect recent posts per handle."""
        now = ctx.now or utcnow()
        self.skipped_private = []
        self.skipped_missing = []
        self.last_errors = []
        if self.circuit_open:
            return []
        if self._loader is None:
            try:
                self._loader = InstaloaderLoader()
            except ImportError as exc:
                self.circuit_open = True
                self.circuit_reason = (
                    "instaloader not installed: pip install instaloader")
                self.last_errors.append(f"{type(exc).__name__}: {exc}")
                return []
        packets: list[AssetPacket] = []
        for handle in self.handles:
            if self.circuit_open:
                break
            self._pace()
            try:
                profile = self._loader.profile(handle)
            except Exception as exc:
                if type(exc).__name__ in _NOT_FOUND_NAMES:
                    self.skipped_missing.append(handle)
                    continue
                if self._is_circuit_error(exc):
                    self.circuit_open = True
                    self.circuit_reason = f"{type(exc).__name__}: {exc}"
                    self.last_errors.append(self.circuit_reason)
                    break
                self.last_errors.append(f"{handle}: "
                                        f"{type(exc).__name__}: {exc}")
                continue
            if getattr(profile, "is_private", False):
                # Boundary: private profiles are never collected.
                self.skipped_private.append(handle)
                continue
            try:
                posts = profile.get_posts()
                count = 0
                for post in posts:
                    if count >= self.max_posts_per_handle:
                        break
                    packets.append(post_to_packet(post, handle, now=now))
                    count += 1
            except Exception as exc:
                if self._is_circuit_error(exc):
                    self.circuit_open = True
                    self.circuit_reason = f"{type(exc).__name__}: {exc}"
                    self.last_errors.append(self.circuit_reason)
                    break
                self.last_errors.append(f"{handle}: "
                                        f"{type(exc).__name__}: {exc}")
                continue
        return packets


def build_instagram_adapters(config, max_posts_per_handle: int = 10,
                             loader=None):
    """Build the Instagram adapter from the plain-text config.

    Reads ``[mirrors] instagram`` as comma-separated handles. Empty or
    missing -> [] (same convention as the RSS mirrors: unconfigured
    surface, no adapter). ``loader`` is a test seam only.
    """
    handles: list[str] = []
    try:
        raw = config.get("mirrors", "instagram", fallback="")
    except Exception:
        raw = ""
    for part in str(raw or "").split(","):
        handle = part.strip().lstrip("@")
        if handle:
            handles.append(handle)
    if not handles:
        return []
    return [InstaloaderAdapter(handles,
                               max_posts_per_handle=max_posts_per_handle,
                               loader=loader)]
