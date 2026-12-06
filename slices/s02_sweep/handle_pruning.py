"""Task 19 — auto-prune dead / parked handles after 3 zero-activity cycles.

A handle is dead when it has had three consecutive cycles with zero
activity AND zero inbound mentions. Pruned handles leave the active
roster and are recorded in the cold-storage log (append-only JSONL) so
the decision is auditable and the handle can be revived later by
re-adding it. Nothing here deletes evidence — only roster membership.
"""

from __future__ import annotations

from mittified_monitor.core.models import utcnow
from mittified_monitor.core.store import JsonlStore

# HandleState is structural here (duck-typed): any object with
# handle / surface / consecutive_zero_cycles / mentions_in_window /
# last_poll_at. Importing the sibling module by name would shadow the
# well-known `schedule` package, so this module stays import-free.


class HandlePruner:
    """Evaluates handle states and moves dead ones to cold storage."""

    def __init__(self, base: str | None = None, zero_cycle_limit: int = 3):
        self.zero_cycle_limit = zero_cycle_limit
        self._cold_log = JsonlStore("cold_handles", base)

    def evaluate(self, state) -> str:
        """``"prune"`` when dead by the SOP rule, else ``"keep"``."""
        if (state.consecutive_zero_cycles >= self.zero_cycle_limit
                and state.mentions_in_window == 0):
            return "prune"
        return "keep"

    def prune(self, states: list,
              now: str | None = None) -> tuple[list, list]:
        """Split ``states`` into (kept, pruned); log pruned to cold storage."""
        now = now or utcnow()
        kept, pruned = [], []
        for state in states:
            if self.evaluate(state) == "prune":
                pruned.append(state)
                self._cold_log.append({
                    "handle": state.handle,
                    "surface": state.surface,
                    "pruned_at": now,
                    "reason": (
                        f"{state.consecutive_zero_cycles} consecutive "
                        "zero-activity cycles, zero inbound mentions"
                    ),
                    "last_poll_at": state.last_poll_at,
                })
            else:
                kept.append(state)
        return kept, pruned

    def cold_handles(self) -> list[dict]:
        return self._cold_log.read_all()
