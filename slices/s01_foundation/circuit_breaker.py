"""Circuit breaker — SOP task 9.

Pauses a platform at the FIRST rate-limit warning, captcha, or blank
response. Never retries into a flag: while open, the platform is skipped
entirely; after the cooldown it allows exactly one probe, and a second
failure re-trips it. State is persisted as flat JSON so a restart never
forgets a pause.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field

CAPTCHA_MARKERS = (
    "captcha",
    "verify you are human",
    "are you a robot",
    "unusual traffic",
    "please verify",
)

LOGIN_MARKERS = ("sign in", "log in", "login", "sign-in", "log-in")


def classify_response(status: int, headers: dict | None, body: bytes | str | None) -> str:
    """Classify a fetch outcome. One of ok | rate_limited | captcha | blank |
    login_wall | error."""
    headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    if isinstance(body, bytes):
        text = body.decode("utf-8", errors="replace")
    else:
        text = body or ""
    lowered = text.lower()

    if status == 429:
        return "rate_limited"
    if headers.get("retry-after") is not None:
        return "rate_limited"
    if headers.get("x-ratelimit-remaining") == "0":
        return "rate_limited"
    if any(m in lowered for m in CAPTCHA_MARKERS):
        return "captcha"
    if status in (401, 403) and any(m in lowered for m in LOGIN_MARKERS):
        return "login_wall"
    if status == 200 and not text.strip():
        return "blank"
    if status == 0:
        return "error"
    if 200 <= status < 300:
        return "ok"
    if status in (401, 403):
        return "login_wall"
    return "error"


TRIP_CLASSES = ("rate_limited", "captcha", "blank")


@dataclass
class BreakerState:
    state: str = "closed"  # closed | open | half_open
    tripped_at: float = 0.0
    trip_reason: str = ""
    blocked_reason: str = ""


class CircuitBreaker:
    """Per-platform breaker. First trip is immediate; no retries while open."""

    def __init__(
        self,
        platform: str,
        cooldown_s: float = 3600.0,
        clock=None,
        state_path: str | None = None,
    ):
        self.platform = platform
        self.cooldown_s = cooldown_s
        self._clock = clock or time.time
        self.state_path = state_path
        self.state = self._load()

    def _load(self) -> BreakerState:
        if not self.state_path or not os.path.exists(self.state_path):
            return BreakerState()
        try:
            with open(self.state_path, encoding="utf-8") as f:
                data = json.load(f)
            return BreakerState(
                state=data.get("state", "closed"),
                tripped_at=float(data.get("tripped_at", 0.0)),
                trip_reason=data.get("trip_reason", ""),
                blocked_reason=data.get("blocked_reason", ""),
            )
        except (json.JSONDecodeError, OSError, ValueError, TypeError):
            return BreakerState()

    def _save(self) -> None:
        if not self.state_path:
            return
        parent = os.path.dirname(self.state_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "platform": self.platform,
                    "state": self.state.state,
                    "tripped_at": self.state.tripped_at,
                    "trip_reason": self.state.trip_reason,
                    "blocked_reason": self.state.blocked_reason,
                },
                f,
                ensure_ascii=False,
                indent=1,
            )

    def allow(self) -> bool:
        """True if a fetch may proceed. Open -> False until cooldown, then one probe."""
        if self.state.state == "closed":
            return True
        if self.state.state == "open":
            if self._clock() >= self.state.tripped_at + self.cooldown_s:
                self.state.state = "half_open"
                self._save()
                return True
            return False
        return True  # half_open: the single probe is allowed

    def record(self, classification: str) -> None:
        """Feed a classify_response() outcome back in. Trips on first hit."""
        if classification in TRIP_CLASSES:
            if self.state.state == "open":
                return  # already paused; never extend by retrying into it
            now = self._clock()
            self.state = BreakerState(
                state="open",
                tripped_at=now,
                trip_reason=classification,
                blocked_reason=(
                    f"{classification}: {self.platform} paused at first "
                    f"{classification} signal (task 9); no retry into a flag"
                ),
            )
            self._save()
            return
        if classification == "ok" and self.state.state == "half_open":
            self.state = BreakerState(state="closed")
            self._save()

    @property
    def blocked_reason(self) -> str:
        return self.state.blocked_reason if self.state.state == "open" else ""
