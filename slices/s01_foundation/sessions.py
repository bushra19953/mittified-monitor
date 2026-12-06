"""Session isolation — SOP tasks 2 and 3.

Automated sessions live in a dedicated isolated profile directory under the
app data dir. Real browser profiles and real login cookies are never read,
written, or loaded: any state file outside the isolated dir, or any state
carrying authenticated cookies for Zubair's real assets (YouTube, AdSense,
Google, Meta/Facebook/Instagram), is refused.

When a session expires, monitoring falls back to unauthenticated public
surfaces (RSS, official embeds, public search) — never to a login.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from mittified_monitor.core.models import data_dir

# Substrings (lowercased, backslash-normalised) that identify a REAL browser
# profile directory. An automated session must never point at one of these.
REAL_PROFILE_MARKERS = (
    "google\\chrome\\user data",
    "chromium\\user data",
    "microsoft\\edge\\user data",
    "mozilla\\firefox\\profiles",
    "brave\\user data",
    "opera\\user data",
)

# Domains whose authenticated cookies belong to Zubair's real assets.
PROTECTED_DOMAINS = (
    "youtube.com",
    "google.com",
    "adsense.google.com",
    "facebook.com",
    "instagram.com",
    "meta.com",
)

# Cookie names that indicate an authenticated session (case-insensitive).
AUTH_COOKIE_NAMES = {
    "sid", "hsid", "ssid", "apisid", "sapisid",
    "c_user", "xs", "sb", "datr",
    "sessionid", "ds_user_id", "shbid", "shbts",
}


class AssetIsolationError(ValueError):
    """Raised when an automated session would touch a real login/profile."""


class SessionExpired(RuntimeError):
    """Raised by an adapter when its session dies mid-poll (task 2).

    The sweep runner catches this (never the adapter's caller) and
    switches that surface to its unauthenticated fallback plan via
    :meth:`IsolatedSession.expired_fallback` — the sweep continues on
    public surfaces instead of dying or re-logging in.
    """


def _normalise_path(path: str) -> str:
    return os.path.normpath(path).replace("/", "\\").lower()


def guard_real_profile_path(path: str) -> None:
    """Refuse any path that points at a real browser profile directory."""
    norm = _normalise_path(path)
    for marker in REAL_PROFILE_MARKERS:
        if marker in norm:
            raise AssetIsolationError(
                f"refused real browser profile path: {path!r} "
                f"(matches {marker!r}); automated sessions stay isolated"
            )


def isolated_profile_dir(base: str | None = None) -> str:
    """The one directory automated sessions may live in."""
    path = os.path.join(base or data_dir(), "sessions", "isolated")
    os.makedirs(path, exist_ok=True)
    return path


def _cookie_is_protected_auth(cookie: dict) -> str | None:
    """Return a reason if this cookie is a protected authenticated cookie."""
    domain = str(cookie.get("domain", "")).lower().lstrip(".")
    name = str(cookie.get("name", "")).lower()
    if not domain or not name:
        return None
    protected = any(domain == d or domain.endswith("." + d) for d in PROTECTED_DOMAINS)
    if not protected:
        return None
    if name in AUTH_COOKIE_NAMES or "session" in name or "auth" in name:
        return f"authenticated cookie {name!r} for protected domain {domain!r}"
    return None


def validate_storage_state(state: dict) -> None:
    """Refuse storage state carrying real-login cookies (task 3)."""
    if not isinstance(state, dict):
        raise AssetIsolationError("storage state must be a JSON object")
    for origin in state.get("origins", []) or []:
        for item in origin.get("localStorage", []) or []:
            if str(item.get("name", "")).lower() in AUTH_COOKIE_NAMES:
                raise AssetIsolationError(
                    "storage state carries authenticated localStorage for a real asset"
                )
    for cookie in state.get("cookies", []) or []:
        reason = _cookie_is_protected_auth(cookie)
        if reason:
            raise AssetIsolationError(
                f"storage state carries a real-login cookie ({reason}); refused"
            )


# Unauthenticated public fallbacks, per platform (task 2). No login anywhere.
FALLBACK_SURFACES = {
    "youtube": {"mode": "rss", "note": "public channel/video RSS + public search; no login"},
    "instagram": {"mode": "embed", "note": "official public embeds + public search; no login"},
    "x": {"mode": "public_search", "note": "public search index; no login"},
    "facebook": {"mode": "public_search", "note": "public pages via search index; no login"},
    "tiktok": {"mode": "mirror", "note": "Shorts/Reels reposts + X clip accounts; no login"},
    "news": {"mode": "rss", "note": "news desk RSS / public police-FIR bulletins; no login"},
}


def fallback_plan(platform: str) -> dict:
    """Public surface to use when a platform session expires (task 2)."""
    plan = FALLBACK_SURFACES.get(platform)
    if plan is None:
        return {"mode": "public_search", "note": "public search index; no login"}
    return dict(plan)


@dataclass
class IsolatedSession:
    """One automation-only browser session. Never a real login."""

    profile_dir: str
    created_at: str = ""
    last_used_at: str = ""

    @property
    def storage_state_path(self) -> str:
        return os.path.join(self.profile_dir, "storage_state.json")

    @classmethod
    def new(cls, base: str | None = None, created_at: str = "") -> "IsolatedSession":
        profile = isolated_profile_dir(base)
        guard_real_profile_path(profile)
        return cls(profile_dir=profile, created_at=created_at)

    def load(self) -> dict:
        """Return stored state, or {} when none exists. Never reads elsewhere."""
        guard_real_profile_path(self.storage_state_path)
        if not os.path.exists(self.storage_state_path):
            return {}
        with open(self.storage_state_path, encoding="utf-8") as f:
            state = json.load(f)
        validate_storage_state(state)
        return state

    def save(self, state: dict) -> None:
        """Persist automation-only state after the isolation check."""
        guard_real_profile_path(self.storage_state_path)
        validate_storage_state(state)
        with open(self.storage_state_path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)

    def expired_fallback(self, platform: str) -> dict:
        """What to use instead when this session has expired (task 2)."""
        plan = fallback_plan(platform)
        return {"platform": platform, "session_expired": True, **plan}
