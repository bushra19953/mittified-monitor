"""Alert hysteresis (SOP task 73).

Borderline drama must not spam notifications: an alert needs a HIGH bar to
trigger and a LOWER bar to clear, so a value wobbling between the two
keeps its current state instead of flapping.

    value >= trigger  -> alerting
    value <  clear    -> idle
    clear <= value < trigger -> state unchanged

State is a plain dataclass so the caller can persist it (e.g. via
``core.store.JsonlStore``) and rebuild it on restart. No I/O here.
"""

from __future__ import annotations

from dataclasses import dataclass

from mittified_monitor.core.models import utcnow

IDLE = "idle"
ALERTING = "alerting"


@dataclass
class HysteresisState:
    state: str = IDLE
    last_value: float = 0.0
    triggered_at: str = ""
    cleared_at: str = ""
    trigger_count: int = 0

    def to_dict(self) -> dict:
        return {
            "state": self.state,
            "last_value": self.last_value,
            "triggered_at": self.triggered_at,
            "cleared_at": self.cleared_at,
            "trigger_count": self.trigger_count,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "HysteresisState":
        return cls(
            state=data.get("state", IDLE),
            last_value=float(data.get("last_value", 0.0)),
            triggered_at=data.get("triggered_at", ""),
            cleared_at=data.get("cleared_at", ""),
            trigger_count=int(data.get("trigger_count", 0)),
        )


class AlertHysteresis:
    """One alert channel with separate trigger/clear thresholds."""

    def __init__(self, trigger: float, clear: float, state: HysteresisState | None = None):
        if trigger <= clear:
            raise ValueError(
                f"hysteresis needs trigger > clear, got trigger={trigger} clear={clear}"
            )
        self.trigger = trigger
        self.clear = clear
        self.state = state or HysteresisState()

    def update(self, value: float, at: str | None = None) -> str:
        """Feed a new value; return the (possibly unchanged) state."""
        at = at or utcnow()
        self.state.last_value = value
        if self.state.state == IDLE and value >= self.trigger:
            self.state.state = ALERTING
            self.state.triggered_at = at
            self.state.trigger_count += 1
        elif self.state.state == ALERTING and value < self.clear:
            self.state.state = IDLE
            self.state.cleared_at = at
        return self.state.state

    @property
    def is_alerting(self) -> bool:
        return self.state.state == ALERTING
