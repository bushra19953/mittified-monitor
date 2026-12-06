"""Surface-independence registry — SOP task 6.

Every platform is a registered surface with its own collector. A layout
break, block, or exception on one surface is contained to that surface:
run_all() never lets one failure stall the remaining surfaces, and every
failure names its reason. Pause/drop/resume state persists as one flat
JSON snapshot so a restart keeps the registry honest.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Callable

from mittified_monitor.core.models import data_dir, utcnow


@dataclass
class Surface:
    name: str
    platform: str
    collector: Callable[[], list]  # returns items (any shape); may raise
    state: str = "enabled"  # enabled | paused | dropped
    blocked_reason: str = ""
    last_error: str = ""
    last_run_at: str = ""


@dataclass
class SurfaceResult:
    name: str
    platform: str
    ok: bool
    skipped: bool = False
    items: list = field(default_factory=list)
    error: str = ""
    blocked_reason: str = ""


class SurfaceRegistry:
    """Owns the platform surfaces. One failure never stalls the rest."""

    def __init__(self, state_path: str | None = None):
        self.state_path = state_path or os.path.join(data_dir(), "surfaces.json")
        self._surfaces: dict[str, Surface] = {}
        self._snapshot = self._load_snapshot()

    def _load_snapshot(self) -> dict:
        if not os.path.exists(self.state_path):
            return {}
        try:
            with open(self.state_path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (json.JSONDecodeError, OSError):
            return {}

    def _save_snapshot(self) -> None:
        parent = os.path.dirname(self.state_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        snap = {
            name: {"state": s.state, "blocked_reason": s.blocked_reason}
            for name, s in self._surfaces.items()
        }
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=1, sort_keys=True)

    def register(self, surface: Surface) -> None:
        snap = self._snapshot.get(surface.name, {})
        if snap:
            surface.state = snap.get("state", surface.state)
            surface.blocked_reason = snap.get("blocked_reason", "")
        self._surfaces[surface.name] = surface
        self._save_snapshot()

    def pause(self, name: str, reason: str) -> None:
        self._set_state(name, "paused", reason)

    def drop(self, name: str, reason: str) -> None:
        self._set_state(name, "dropped", reason)

    def resume(self, name: str) -> None:
        self._set_state(name, "enabled", "")

    def _set_state(self, name: str, state: str, reason: str) -> None:
        surface = self._surfaces[name]
        surface.state = state
        surface.blocked_reason = reason
        self._save_snapshot()

    def run_all(self) -> list[SurfaceResult]:
        """Run every enabled surface. Failures are contained per surface."""
        results: list[SurfaceResult] = []
        for surface in self._surfaces.values():
            if surface.state != "enabled":
                results.append(
                    SurfaceResult(
                        name=surface.name,
                        platform=surface.platform,
                        ok=False,
                        skipped=True,
                        blocked_reason=surface.blocked_reason
                        or f"surface {surface.state}",
                    )
                )
                continue
            try:
                items = surface.collector() or []
            except Exception as exc:  # contained: other surfaces still run
                surface.last_error = str(exc)
                surface.last_run_at = utcnow()
                results.append(
                    SurfaceResult(
                        name=surface.name,
                        platform=surface.platform,
                        ok=False,
                        error=str(exc),
                        blocked_reason=f"collector failed: {exc}",
                    )
                )
                continue
            surface.last_error = ""
            surface.last_run_at = utcnow()
            results.append(
                SurfaceResult(
                    name=surface.name,
                    platform=surface.platform,
                    ok=True,
                    items=list(items),
                )
            )
        return results

    @property
    def surfaces(self) -> dict[str, Surface]:
        return dict(self._surfaces)
