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
    """Per-host request pacing with a >= 2s floor."""

    def __init__(
        self,
        min_interval_s: float = MIN_INTERVAL_S,
        jitter_s: float = JITTER_S,
        clock=None,
        sleep=None,
        rng: random.Random | None = None,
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

    def cycle_delay_s(self, base_hours: float = 1.0, span_hours: float = 1.0) -> float:
        """Jittered 1–2h check cycle (task 18 cadence)."""
        return (base_hours + self._rng.uniform(0, span_hours)) * 3600.0

    def spike_delay_s(self) -> float:
        """20–30 min re-check on an active spike."""
        return self._rng.uniform(20.0, 30.0) * 60.0

    def stale_delay_s(self) -> float:
        """24h backoff on a stale handle."""
        return 24.0 * 3600.0
