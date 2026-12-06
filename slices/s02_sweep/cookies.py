"""Task 11 — read-only browser cookies for passive sweeps.

A passive sweep may present cookies from a *dedicated* Playwright
``storage_state.json`` file so public pages render as a signed-out reader
would see them. The jar is strictly read-only:

* cookies are loaded into memory once and never written back;
* only Playwright storage-state JSON is accepted — a live browser's SQLite
  cookie store (``Cookies``) cannot be loaded here by construction, so the
  sweep can never touch Zubair's real YouTube / AdSense / Meta / Google
  logins (SOP task 3);
* :meth:`ReadOnlyCookieJar.verify_unchanged` re-hashes the source file so a
  test or operator can prove the sweep left it untouched.

There is intentionally no ``save`` / ``set_cookie`` / ``clear`` method.

Cookie-less sweep (task 11, resolved 2026-12-06): no production fetch
path in this codebase consumes this jar, and that is deliberate, not an
oversight. Every live adapter is an unauthenticated public fetch — RSS
(``rss.py``), Facebook public pages (``facebook.py``), FxTwitter
(``fxtwitter.py``), TikTok via yt-dlp with no cookiefile
(``tiktok.py``), Instagram via instaloader anonymous
(``instagram.py``), Reddit Arctic (``reddit_arctic.py``), and the
comment/story collectors — all plain ``urllib`` / library calls that
send no ``Cookie`` header and hold no session. There is no Playwright
session anywhere in s01/s02, so there is no passive sweep that could
present cookies, and wiring the jar into an RSS fetch would *add* an
identity to a request that is public by design. The sweep is therefore
explicitly cookie-less: ``SweepContext.cookie_jars`` stays empty, the
runner never populates it, and ``tests/test_cookies.py`` proves no
``Cookie`` header leaves on any fetch path. This jar stays as the
read-only mechanism for a future Playwright passive-sweep adapter, if
one is ever built; its read-only guarantees (no write path,
``verify_unchanged``) are proven by the tests in this slice.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlparse


@dataclass(frozen=True)
class SweepCookie:
    """One cookie, as stored in a Playwright storage_state.json file."""

    name: str
    value: str
    domain: str
    path: str = "/"
    expires: float = -1  # -1 = session cookie
    secure: bool = False
    http_only: bool = False

    def matches(self, url: str, now: float | None = None) -> bool:
        """True when this cookie should be sent for ``url``."""
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        domain = self.domain.lstrip(".").lower()
        if host != domain and not host.endswith("." + domain):
            return False
        if not parsed.path.startswith(self.path):
            return False
        if self.secure and parsed.scheme != "https":
            return False
        if self.expires > 0:
            ts = now if now is not None else datetime.now(timezone.utc).timestamp()
            if self.expires <= ts:
                return False
        return True


def _fingerprint(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def load_storage_state(path: str) -> list[SweepCookie]:
    """Load cookies from a Playwright ``storage_state.json`` file.

    Raises ``ValueError`` for anything that is not storage-state JSON
    (including a live browser profile file) and ``FileNotFoundError``
    when the file is missing.
    """
    if not path.lower().endswith(".json"):
        raise ValueError(
            f"refusing non-JSON cookie source {path!r}: only a Playwright "
            "storage_state.json is accepted; live browser cookie stores are "
            "never loaded"
        )
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or "cookies" not in data:
        raise ValueError(
            f"{path!r} is not a Playwright storage_state file "
            "(missing top-level 'cookies' key)"
        )
    cookies = []
    for raw in data["cookies"]:
        cookies.append(
            SweepCookie(
                name=str(raw["name"]),
                value=str(raw.get("value", "")),
                domain=str(raw.get("domain", "")),
                path=str(raw.get("path", "/")),
                expires=float(raw.get("expires", -1)),
                secure=bool(raw.get("secure", False)),
                http_only=bool(raw.get("httpOnly", False)),
            )
        )
    return cookies


class ReadOnlyCookieJar:
    """In-memory cookies for one surface. No write path exists."""

    def __init__(self, cookies: list[SweepCookie], source_path: str,
                 fingerprint: str):
        self._cookies = list(cookies)
        self.source_path = source_path
        self._fingerprint = fingerprint

    @classmethod
    def load(cls, path: str) -> "ReadOnlyCookieJar":
        """Load a jar from a Playwright storage_state.json file."""
        return cls(load_storage_state(path), path, _fingerprint(path))

    @property
    def cookies(self) -> tuple[SweepCookie, ...]:
        return tuple(self._cookies)

    def cookies_for(self, url: str, now: float | None = None) -> list[SweepCookie]:
        return [c for c in self._cookies if c.matches(url, now)]

    def header_for(self, url: str, now: float | None = None) -> str:
        """``Cookie:`` header value for ``url`` ("" when nothing matches)."""
        matched = self.cookies_for(url, now)
        return "; ".join(f"{c.name}={c.value}" for c in matched)

    def verify_unchanged(self) -> bool:
        """True when the source file is byte-identical to load time."""
        if not os.path.exists(self.source_path):
            return False
        return _fingerprint(self.source_path) == self._fingerprint
