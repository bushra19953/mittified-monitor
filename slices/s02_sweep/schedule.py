"""Task 18 — jittered 1-2h delta cycles (20-30 min on spikes, 24h stale backoff).

Only changed anomalies go to Gemini Web, so polling must be cheap and
unpredictable: a normal handle is re-polled after a jittered 1-2 hours,
a handle in an active spike after a jittered 20-30 minutes, and a stale
handle (two quiet cycles) after 24 hours. The scheduler is deterministic
under a seeded ``random.Random`` so tests can pin exact delays.
"""

from __future__ import annotations

import json
import os
import random
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone


def _parse_ts(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


@dataclass
class HandleState:
    """Per-handle polling state (slice-local; persisted as JSON)."""

    handle: str
    surface: str
    last_poll_at: str = ""
    consecutive_zero_cycles: int = 0
    mentions_in_window: int = 0
    spike: bool = False
    next_poll_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "HandleState":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in d.items() if k in known})


class CycleScheduler:
    """Computes jittered next-poll times and tracks handle activity."""

    def __init__(self, config, state_path: str | None = None,
                 rng: random.Random | None = None):
        self.cycle_min = config.getfloat("pacing", "cycle_min_minutes")
        self.cycle_max = config.getfloat("pacing", "cycle_max_minutes")
        self.spike_min = config.getfloat("pacing", "spike_min_minutes")
        self.spike_max = config.getfloat("pacing", "spike_max_minutes")
        self.stale_backoff_h = config.getfloat("pacing", "stale_backoff_hours")
        self.rng = rng or random.Random()
        self.state_path = state_path

    def next_delay(self, state: HandleState) -> timedelta:
        """Jittered delay before this handle's next poll."""
        if state.spike:
            minutes = self.rng.uniform(self.spike_min, self.spike_max)
            return timedelta(minutes=minutes)
        if state.consecutive_zero_cycles >= 2:
            return timedelta(hours=self.stale_backoff_h)
        minutes = self.rng.uniform(self.cycle_min, self.cycle_max)
        return timedelta(minutes=minutes)

    def schedule_next(self, state: HandleState,
                      now: datetime | None = None) -> HandleState:
        now = now or datetime.now(timezone.utc)
        state.next_poll_at = (now + self.next_delay(state)).isoformat(
            timespec="seconds")
        return state

    def record_outcome(self, state: HandleState, activity_count: int,
                       mentions: int, now: datetime | None = None) -> HandleState:
        """Fold one cycle's outcome into the state and re-schedule it."""
        now = now or datetime.now(timezone.utc)
        state.last_poll_at = now.isoformat(timespec="seconds")
        if activity_count > 0:
            state.consecutive_zero_cycles = 0
        else:
            state.consecutive_zero_cycles += 1
        state.mentions_in_window = mentions
        return self.schedule_next(state, now)

    def due(self, states: list[HandleState],
            now: datetime | None = None) -> list[HandleState]:
        """Handles whose next poll time has arrived (or was never set)."""
        now = now or datetime.now(timezone.utc)
        out = []
        for state in states:
            nxt = _parse_ts(state.next_poll_at)
            if nxt is None or nxt <= now:
                out.append(state)
        return out

    def load_states(self) -> list[HandleState]:
        if not self.state_path or not os.path.exists(self.state_path):
            return []
        with open(self.state_path, encoding="utf-8") as f:
            return [HandleState.from_dict(d) for d in json.load(f)]

    def save_states(self, states: list[HandleState]) -> None:
        if not self.state_path:
            return
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump([s.to_dict() for s in states], f, ensure_ascii=False,
                      indent=2)
