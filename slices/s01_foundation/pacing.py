"""Pacing — SOP task 7.

Human-speed collection: at least 2 seconds between requests to the same
host, plus jitter. Check cycles are jittered 1–2h (20–30 min on active
spikes, 24h backoff on stale handles). Clock, sleeper and RNG are
injectable so tests prove the floor without real sleeping.
"""

from __future__ import annotations

import random
import time

MIN_INTERVAL_S = 2.0  # hard per-host floor
JITTER_S = 1.0  # extra random delay on top of the floor


class Pacer:
    """Per-host request pacing with a >= 2s floor.

    Task 48 wiring: an attention map (from
    ``s05_spillover.attention.shift_attention``) overrides the cycle
    delay per surface — a surface breaking >= 25% of recent stories
    first re-polls after ~its attention interval (20 min), a backed-off
    surface after ~24h, a baseline surface after the usual jittered
    1–2h. With no map (default) behaviour is exactly the old one.
    """

    def __init__(
        self,
        min_interval_s: float = MIN_INTERVAL_S,
        jitter_s: float = JITTER_S,
        clock=None,
        sleep=None,
        rng: random.Random | None = None,
        attention_map: dict | None = None,
    ):
        if min_interval_s < MIN_INTERVAL_S:
            raise ValueError(
                f"per-host floor is {MIN_INTERVAL_S}s; {min_interval_s}s is too fast"
            )
        self.min_interval_s = min_interval_s
        self.jitter_s = jitter_s
        self._clock = clock or time.monotonic
        self._sleep = sleep or time.sleep
        self._rng = rng or random.Random()
        self._last: dict[str, float] = {}
        self._attention: dict[str, int] = {}
        if attention_map:
            self.apply_attention(attention_map)

    def apply_attention(self, attention_map: dict) -> None:
        """Install a task-48 attention map for per-surface cycle delays.

        Accepts the shift_attention dict-of-dicts form
        (``{"tiktok": {"poll_interval_min": 20, ...}}``) and the plain
        ``{"tiktok": 20}`` form; entries that do not parse are ignored.
        """
        for platform, entry in (attention_map or {}).items():
            if isinstance(entry, dict):
                try:
                    self._attention[platform] = int(
                        entry.get("poll_interval_min", 90))
                except (TypeError, ValueError):
                    continue
            elif isinstance(entry, (int, float)):
                self._attention[platform] = int(entry)

    def interval_min_for(self, surface: str) -> int | None:
        """Attention interval (minutes) for ``surface``, or None if the
        surface has no attention entry (baseline pacing applies)."""
        return self._attention.get(surface)

    def next_interval_s(self) -> float:
        """One paced gap: floor + uniform jitter."""
        return self.min_interval_s + self._rng.uniform(0, self.jitter_s)

    def wait(self, host: str) -> float:
        """Sleep until the per-host floor has passed. Returns seconds slept."""
        now = self._clock()
        last = self._last.get(host)
        slept = 0.0
        if last is not None:
            due = last + self.min_interval_s
            if now < due:
                slept = due - now
                self._sleep(slept)
                now = self._clock()
        # Jitter is applied by the caller between cycles, not inside a burst;
        # the floor itself is the burst cap. Record the (post-sleep) time.
        self._last[host] = now
        return slept

    def cycle_delay_s(self, base_hours: float = 1.0, span_hours: float = 1.0,
                      surface: str | None = None) -> float:
        """Jittered 1–2h check cycle (task 18 cadence).

        With ``surface`` set and an attention map installed, the delay
        is that surface's attention interval (±10% jitter) instead:
        ~20 min for a first-break leader, ~24h for a backed-off surface.
        Without a surface or a map entry, the old 1–2h jitter applies.
        """
        interval = self._attention.get(surface) if surface else None
        if interval is not None:
            return max(MIN_INTERVAL_S,
                       interval * 60.0 * self._rng.uniform(0.9, 1.1))
        return (base_hours + self._rng.uniform(0, span_hours)) * 3600.0

    def spike_delay_s(self) -> float:
        """20–30 min re-check on an active spike."""
        return self._rng.uniform(20.0, 30.0) * 60.0

    def stale_delay_s(self) -> float:
        """24h backoff on a stale handle."""
        return 24.0 * 3600.0
