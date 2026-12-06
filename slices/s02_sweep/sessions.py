"""IG/FB stories logged-in session plumbing (Bushra's pick, 2026-12-06).

A logged-in session is ALLOWED for Instagram and Facebook stories
only: an isolated, read-only Playwright ``storage_state.json`` from a
ONE-TIME human login on a DEDICATED account. This module is the
plumbing — path resolution, format validation, read-only guarantees,
halt-on-captcha/429, and the two transports the story adapters use:

* Instagram stories: the storage-state cookies are transferred into
  the instaloader loader's own cookie jar
  (:func:`apply_session_cookies_to_loader`), so the existing
  ``get_stories`` mapping keeps working — only the auth changes.
* Facebook stories: page HTML is fetched through a Playwright browser
  context opened with the storage state (:class:`SessionBrowser`),
  so a logged-in Page HTML carries story content instead of a 302
  to login.php; the existing bucket parser then works unchanged.

Hard boundaries (SOP tasks 2, 3, 9 + Bushra's pick):

* ISOLATED: the file lives under ``<data dir>/sessions/`` and is
  never shared with any other login. Default path is
  ``<data dir>/sessions/storage_state.json``; config key
  ``[sessions] storage_state`` overrides it (absolute, or relative
  to the data dir). The file is loaded ONLY when present — when it
  is absent both story adapters keep their current anonymous
  behaviour with zero change.
* READ-ONLY: the file is loaded into memory once and never written
  back. There is no save / set / clear path anywhere in this module.
  :meth:`SessionState.verify_unchanged` re-hashes the source file
  so an operator can prove the sweep left it untouched. The
  browser transport only ever navigates and reads page content —
  no clicks, no follows, no posts, no profile changes, no writes
  to the account. The cookie transfer only SETS cookies in the
  loader's in-memory jar; it never writes the file.
* HALT on captcha / 429: the first 429 response or captcha marker
  halts the adapter — the browser context is closed, the halt is
  recorded in ``halt_reason``, and the adapter stops for the rest
  of the run. No retry loops, no backoff-into-the-flag, no evasion,
  no proxy rotation, no anti-detect (CONTRACT task 9).
* NO LOGIN HERE: this module never logs in, never creates an
  account, never asks for or stores a password. The real
  ``storage_state.json`` must be created by a HUMAN one-time login
  on the dedicated account (see the one-time-login steps in the
  module docstring of ``stories.py`` / the report). Until that file
  exists, the session path is inert.
* NO REAL DATA IN TESTS: tests use fixture storage-state files
  with fake cookie values only. Network calls to real platforms
  are forbidden in tests — the browser is always a fake factory.

Playwright dependency note: Playwright is NOT installed in this
project (deliberately removed 2026-12-06 — no Python file imported
it). :class:`SessionBrowser` imports it LAZILY, only when a session
fetch actually runs; when it is missing it raises the named
:class:`PlaywrightNotInstalledError` (``pip install playwright`` +
``playwright install chromium``) instead of silently falling back
to anonymous — a silent fallback would change identity semantics
and hide the breakage. The anonymous adapters are unaffected.
TikTok stories stay login-free and are never touched by this module.
"""

from __future__ import annotations

import json
import os

# Dual import context: under `python -m mittified_monitor` the
# slices/ dir is on sys.path (package form works); slice tests run
# with the slice dir itself on sys.path (bare form works).
try:
    from s02_sweep.cookies import ReadOnlyCookieJar
except ImportError:  # noqa: E402
    from cookies import ReadOnlyCookieJar  # noqa: E402

# Config key + default location for the isolated session file.
SESSION_SECTION = "sessions"
SESSION_KEY = "storage_state"
SESSIONS_SUBDIR = "sessions"
SESSION_FILENAME = "storage_state.json"

# Full phrases from real captcha / challenge pages. Bare words are
# NOT markers: a normal public Facebook Page's HTML contains
# "checkpoint" (a JS route) and "login" dozens of times in scripts —
# the same false-positive lesson as facebook.py's login-wall markers.
_CAPTCHA_HTML_MARKERS = (
    "captcha",
    "verify you're human",
    "verify you are human",
    "are you a robot",
    "confirm you're not a robot",
    "confirm you are not a robot",
    "suspicious login attempt",
    "unusual login attempt",
    "confirm your identity",
    "complete a security check",
    "we've detected automated",
    "we have detected automated",
    "unusual traffic",
    "please verify",
)

# Exception class names that mean "the platform is pushing back".
_HALT_EXCEPTION_NAMES = frozenset({
    "TooManyRequestsException",
})


class SessionFileError(ValueError):
    """The configured session file is present but unusable."""


class SessionHaltError(RuntimeError):
    """The session hit a captcha or 429: adapter must stop, no retry."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class PlaywrightNotInstalledError(ImportError):
    """Playwright is needed for the session browser and is not installed."""


def _default_data_dir() -> str:
    try:
        from mittified_monitor.core.models import data_dir

        return data_dir()
    except Exception:
        return os.environ.get(
            "MITTIFIED_DATA",
            os.path.join(os.environ.get("LOCALAPPDATA",
                                        os.path.expanduser("~")),
                         "MittifiedMonitor"),
        )


def default_session_path(data_dir: str | None = None) -> str:
    """Default isolated session path: ``<data dir>/sessions/`` + file."""
    base = data_dir or _default_data_dir()
    return os.path.join(base, SESSIONS_SUBDIR, SESSION_FILENAME)


def resolve_session_path(config=None,
                         data_dir: str | None = None) -> str | None:
    """Configured session path when the file exists, else None.

    Reads ``[sessions] storage_state`` (absolute path, or relative
    to the data dir); empty/missing -> the default isolated path.
    Returns None when no file is there — the caller then runs
    anonymously. A configured path that EXISTS but is invalid is
    NOT swallowed here: :func:`load_session_state` raises loudly
    for it, so a broken session file can never silently degrade
    to anonymous.
    """
    raw = ""
    try:
        raw = config.get(SESSION_SECTION, SESSION_KEY,
                         fallback="") if config else ""
    except Exception:
        raw = ""
    text = str(raw or "").strip()
    if text:
        path = text if os.path.isabs(text) else os.path.join(
            data_dir or _default_data_dir(), text)
    else:
        path = default_session_path(data_dir)
    return path if os.path.isfile(path) else None


def load_session_state(path: str) -> "SessionState":
    """Load + validate a Playwright storage_state.json file.

    Raises FileNotFoundError when missing and SessionFileError when
    the file is not storage-state JSON (wrong extension, bad JSON,
    missing top-level ``cookies`` key). The file is read once into
    memory; nothing here ever writes it back.

    The file MAY carry a top-level ``username`` (the account handle
    the cookies belong to). Instaloader's stories path refuses to
    run without a logged-in username — cookies alone leave
    ``context.username`` empty and ``get_stories`` raises
    LoginRequiredException before any request. ``SessionState.username``
    is that handle (None when the file does not record it).
    """
    try:
        jar = ReadOnlyCookieJar.load(path)
    except FileNotFoundError:
        raise
    except ValueError as exc:
        raise SessionFileError(str(exc)) from exc
    username = None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        raw = data.get("username") if isinstance(data, dict) else None
        username = str(raw).strip() or None if raw is not None else None
    except Exception:
        username = None
    return SessionState(path, jar, username=username)


def session_state_from_config(config=None,
                              data_dir: str | None = None
                              ) -> "SessionState | None":
    """Config -> loaded SessionState, or None when no file is present.

    This is the coordinator's wiring call: resolve the path, load
    the file when it exists, stay anonymous otherwise.
    """
    path = resolve_session_path(config, data_dir)
    if path is None:
        return None
    return load_session_state(path)


def is_captcha_html(html: str) -> bool:
    """True when page HTML carries a captcha / challenge marker."""
    low = (html or "").lower()
    return any(marker in low for marker in _CAPTCHA_HTML_MARKERS)


def is_rate_limited_status(status) -> bool:
    """True only for HTTP 429 (the circuit-breaker signal)."""
    try:
        return int(status) == 429
    except (TypeError, ValueError):
        return False


def is_halt_exception(exc: Exception) -> bool:
    """True when an exception means captcha / rate-limit pushback.

    Matches by exception NAME (so tests can use fakes without the
    library installed) and by message text: a plain 429 / "rate
    limit" / "captcha" in the message trips the halt. A plain
    LoginRequiredException is NOT a halt — it trips the circuit
    breaker through the adapter's own login path instead.
    """
    if type(exc).__name__ in _HALT_EXCEPTION_NAMES:
        return True
    msg = str(exc).lower()
    return ("429" in msg or "rate limit" in msg
            or "captcha" in msg or "too many requests" in msg)


class SessionState:
    """One loaded, read-only Playwright storage_state.json.

    Wraps :class:`cookies.ReadOnlyCookieJar`: cookies live in
    memory only, and :meth:`verify_unchanged` re-hashes the source
    file so an operator can prove the sweep left it untouched.
    There is intentionally no save / set / clear method.
    """

    def __init__(self, path: str, jar: ReadOnlyCookieJar,
                 username: str | None = None):
        self.path = str(path)
        self._jar = jar
        # Account handle the cookies belong to (top-level 'username'
        # in the storage-state file; None when not recorded). The IG
        # stories loader needs this: instaloader counts a session as
        # logged in only when context.username is set.
        self.username = username

    @classmethod
    def load(cls, path: str) -> "SessionState":
        return load_session_state(path)

    @property
    def cookies(self):
        return self._jar.cookies

    def cookie_header_for(self, url: str) -> str:
        return self._jar.header_for(url)

    def cookies_for_domain(self, domain: str) -> list:
        """Cookies whose domain matches ``domain`` (or its parent)."""
        want = (domain or "").lstrip(".").lower()
        out = []
        for cookie in self._jar.cookies:
            dom = cookie.domain.lstrip(".").lower()
            if want == dom or want.endswith("." + dom):
                out.append(cookie)
        return out

    def verify_unchanged(self) -> bool:
        """True when the source file is byte-identical to load time."""
        return self._jar.verify_unchanged()


def apply_session_cookies_to_loader(loader, session_state) -> int:
    """Transfer storage-state cookies into a loader's cookie jar.

    ``loader`` is an instaloader ``Instaloader`` instance (or a
    ``_RealStoriesLoader`` wrapping one — its ``_instaloader`` is
    used). Cookies are set on the loader context's in-memory
    requests jar only; the storage-state FILE is never written.
    Returns the number of cookies applied. Raises
    SessionFileError when the loader exposes no cookie jar — the
    caller must trip its breaker, never silently poll anonymously.
    """
    target = getattr(loader, "_instaloader", None) or loader
    context = getattr(target, "context", None)
    session = getattr(context, "_session", None)
    jar = getattr(session, "cookies", None)
    if jar is None or not hasattr(jar, "set"):
        raise SessionFileError(
            "cannot apply storage-state cookies: the loader exposes "
            "no cookie jar (no context._session.cookies)")
    count = 0
    for cookie in session_state.cookies:
        jar.set(cookie.name, cookie.value,
                domain=cookie.domain, path=cookie.path)
        count += 1
    return count


class SessionBrowser:
    """Read-only Playwright browser for one logged-in session.

    Opens ONE browser context with the storage state when a session
    is present (``browser.new_context(storage_state=path)``) or an
    anonymous context otherwise, then fetches pages with
    ``page.goto`` + ``page.content()`` only — no clicks, no fills,
    no follows, no posts, no profile changes, no writes of any kind
    to the account. ``browser_factory`` is the test seam
    (``() -> browser`` with ``new_context`` / ``close``); with no
    factory the real Playwright is imported LAZILY on first fetch
    and a missing install raises PlaywrightNotInstalledError.

    Halt discipline: the first HTTP 429 or captcha marker in the
    fetched HTML closes the context, records ``halt_reason``, sets
    ``halted``, and raises :class:`SessionHaltError`. ``fetch``
    after a halt raises again without touching the network — no
    retry loops, no backoff-into-the-flag, no evasion.
    """

    def __init__(self, session_state=None, browser_factory=None,
                 headless: bool = True, timeout_ms: int = 30000):
        self.session_state = session_state
        self.session_mode = "session" if session_state else "anonymous"
        self._browser_factory = browser_factory
        self._headless = headless
        self._timeout_ms = timeout_ms
        self.halted = False
        self.halt_reason = ""
        self.fetch_count = 0
        self._playwright = None
        self._browser = None
        self._context = None

    def _ensure_context(self):
        if self._context is not None:
            return self._context
        if self._browser_factory is not None:
            browser = self._browser_factory()
        else:
            try:
                import importlib
                sync_playwright = importlib.import_module(
                    "playwright.sync_api").sync_playwright
            except ImportError as exc:
                raise PlaywrightNotInstalledError(
                    "playwright is not installed: the session browser "
                    "needs `pip install playwright` + "
                    "`playwright install chromium`; anonymous adapters "
                    "are unaffected") from exc
            self._playwright = sync_playwright().start()
            browser = self._playwright.chromium.launch(
                headless=self._headless)
        self._browser = browser
        if self.session_state is not None:
            self._context = browser.new_context(
                storage_state=str(self.session_state.path))
        else:
            self._context = browser.new_context()
        return self._context

    def _halt(self, reason: str) -> None:
        self.halted = True
        self.halt_reason = reason
        self.close()

    def fetch(self, url: str) -> str:
        """One page's HTML, read-only. Raises SessionHaltError on
        429 / captcha (context closed, no retry); raises
        PlaywrightNotInstalledError when Playwright is missing."""
        if self.halted:
            raise SessionHaltError(self.halt_reason)
        context = self._ensure_context()
        page = context.new_page()
        try:
            response = page.goto(url, wait_until="domcontentloaded",
                                 timeout=self._timeout_ms)
            status = getattr(response, "status", None)
            if is_rate_limited_status(status):
                reason = (f"HTTP 429 from {url}: rate-limited; "
                          "session halted, no retry")
                self._halt(reason)
                raise SessionHaltError(reason)
            html = page.content()
            if is_captcha_html(html):
                reason = (f"captcha/challenge marker in page from "
                          f"{url}: session halted, no retry")
                self._halt(reason)
                raise SessionHaltError(reason)
            self.fetch_count += 1
            return html
        finally:
            try:
                page.close()
            except Exception:
                pass

    def verify_unchanged(self) -> bool:
        """True when the session file is untouched (True when
        anonymous — there is no file to change)."""
        if self.session_state is None:
            return True
        return self.session_state.verify_unchanged()

    def close(self) -> None:
        """Close context + browser + Playwright (best-effort)."""
        for obj in (self._context, self._browser, self._playwright):
            if obj is None:
                continue
            for method in ("close", "stop"):
                close = getattr(obj, method, None)
                if callable(close):
                    try:
                        close()
                    except Exception:
                        pass
                    break
        self._context = None
        self._browser = None
        self._playwright = None
