"""Task 13 — one bounded daily sweep across all six surfaces.

A sweep is a single pass over YouTube, Instagram, News/TV, X, Facebook,
and TikTok in a fixed order, with a hard item cap and a hard wall-clock
budget, and zero babysitting. Surface independence (SOP task 6) is
structural: each surface runs inside its own try/except, so one
surface's failure is recorded and the rest still run.

Every packet is attribution-tagged (task 17) before storage, snapshotted
(task 14), and appended to the ``packets`` JSONL store. Packets that
fail attribution are counted as blocked and written to ``blocked.jsonl``
— never silently dropped, never stored as usable packets. A repeat pass
over the same data never re-stores a packet: ``packet_id`` is deduped
against the store (tasks 13/18) before appending.

Collectors are injected as adapters (``SurfaceAdapter`` protocol). This
slice ships two: :class:`RecordedSampleAdapter` (fixture playback, used
by tests and dry runs) and :class:`rss.RssAdapter` (public RSS/Atom).
Live browser-session adapters belong to s01 / later slices.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Protocol

from mittified_monitor.core.models import (
    AssetPacket,
    from_dict as model_from_dict,
    to_dict,
    utcnow,
)
from mittified_monitor.core.store import JsonlStore

try:  # top-level import (pytest via conftest: slice dir on sys.path)
    from attribution import tag_packet
    from snapshots import SnapshotStore
except ImportError:  # package import (s02_sweep.sweep)
    from .attribution import tag_packet
    from .snapshots import SnapshotStore

SURFACES = ["youtube", "instagram", "news", "x", "facebook", "tiktok",
            "reddit", "podcasts"]


@dataclass
class SweepContext:
    """What an adapter may use during one poll."""

    data_dir: str
    config: object = None  # configparser.ConfigParser
    cookie_jars: dict = field(default_factory=dict)
    now: str = ""
    dry_run: bool = False


class SurfaceAdapter(Protocol):
    """One surface's collector. Must never raise out of ``poll`` lightly —
    the runner catches everything, but an adapter should still fail fast
    on its own rate-cap / login-wall signals via FallbackResolver."""

    surface: str

    def poll(self, ctx: SweepContext) -> list[AssetPacket]:
        ...


@dataclass
class SurfaceOutcome:
    surface: str
    status: str  # ok | failed | skipped
    packets: int = 0
    reason: str = ""
    seconds: float = 0.0


@dataclass
class SweepReport:
    started_at: str
    finished_at: str
    outcomes: list[SurfaceOutcome] = field(default_factory=list)
    total_packets: int = 0
    blocked: int = 0
    duplicates: int = 0  # packets already in the store, skipped, not re-stored

    @property
    def failed_surfaces(self) -> list[str]:
        return [o.surface for o in self.outcomes if o.status == "failed"]


class RecordedSampleAdapter:
    """Adapter that replays a fixture JSONL of packets (tests / dry runs)."""

    def __init__(self, surface: str, fixture_path: str):
        self.surface = surface
        self.fixture_path = fixture_path

    def poll(self, ctx: SweepContext) -> list[AssetPacket]:
        import json

        packets = []
        with open(self.fixture_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                packet = model_from_dict(AssetPacket, json.loads(line))
                if packet.platform == self.surface:
                    packets.append(packet)
        return packets


class SweepRunner:
    """Runs one bounded sweep pass over the given adapters."""

    def __init__(self, base: str | None = None, config=None,
                 max_items_per_surface: int = 50, max_items_total: int = 200,
                 time_budget_s: float = 900):
        from mittified_monitor.core.models import data_dir

        self.base = base or data_dir()
        self.config = config
        self.max_items_per_surface = max_items_per_surface
        self.max_items_total = max_items_total
        self.time_budget_s = time_budget_s
        self._packets = JsonlStore("packets", self.base)
        self._blocked = JsonlStore("blocked", self.base)
        self._snapshots = SnapshotStore(self.base)

    def run(self, adapters: list[SurfaceAdapter],
            now: str | None = None) -> SweepReport:
        now = now or utcnow()
        started = time.monotonic()
        started_at = now
        report = SweepReport(started_at=started_at, finished_at=started_at)
        ctx = SweepContext(data_dir=self.base, config=self.config, now=now)
        # Defect 1 fix (tasks 13/18): a repeat pass must never re-store a
        # packet already in the store. Load known ids once, skip matches.
        seen_ids = {r.get("packet_id") for r in self._packets.read_all()
                    if r.get("packet_id")}
        seen_sources: set[tuple] = set()
        total = 0
        for adapter in adapters:
            surface = adapter.surface
            # One poll per (surface, source): two feeds on the same surface
            # (e.g. two YouTube channels) must both run; the same feed
            # listed twice still runs once. Adapters without a source
            # attribute fall back to the surface name alone.
            source = (getattr(adapter, "feed_url", None)
                      or getattr(adapter, "fixture_path", None)
                      or surface)
            if (surface, source) in seen_sources:
                continue
            seen_sources.add((surface, source))
            if surface not in SURFACES:
                report.outcomes.append(SurfaceOutcome(
                    surface=surface, status="skipped",
                    reason=f"unknown surface {surface!r}"))
                continue
            if total >= self.max_items_total:
                report.outcomes.append(SurfaceOutcome(
                    surface=surface, status="skipped",
                    reason="total item budget reached"))
                continue
            if time.monotonic() - started > self.time_budget_s:
                report.outcomes.append(SurfaceOutcome(
                    surface=surface, status="skipped",
                    reason="time budget reached"))
                continue
            t0 = time.monotonic()
            try:
                packets = adapter.poll(ctx)
            except Exception as exc:  # surface independence: never stall
                report.outcomes.append(SurfaceOutcome(
                    surface=surface, status="failed",
                    reason=f"{type(exc).__name__}: {exc}",
                    seconds=time.monotonic() - t0))
                continue
            accepted = 0
            for packet in packets[: self.max_items_per_surface]:
                if total >= self.max_items_total:
                    break
                tag_packet(packet, now=now)
                if packet.blocked_reason:
                    report.blocked += 1
                    self._blocked.append(to_dict(packet))
                    continue
                if packet.packet_id and packet.packet_id in seen_ids:
                    report.duplicates += 1
                    continue
                self._snapshots.capture(packet, now=now)
                self._packets.append(to_dict(packet))
                if packet.packet_id:
                    seen_ids.add(packet.packet_id)
                accepted += 1
                total += 1
            report.outcomes.append(SurfaceOutcome(
                surface=surface, status="ok", packets=accepted,
                seconds=time.monotonic() - t0))
        report.total_packets = total
        report.finished_at = utcnow()
        return report
