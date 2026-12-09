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

BLOCKER 2 (2026-12-06): podcast intake is hard-capped per sweep
(``[sweep] podcast_max_items_per_sweep``, default 5, shared across all
podcast feeds in the pass) — the real corpus is <2% podcasts, so a
single sweep can no longer flood the store with episodes. The cap is
enforced here in the runner only; the scoring receipt rule for podcast
packets is untouched.

Post-pass wiring (tasks 2, 15, 19, 20): an adapter whose session expires
raises ``SessionExpired`` (s01_foundation.sessions) and the runner
switches that surface to its unauthenticated fallback plan instead of
dying or re-logging in; raw clip caches are pruned on the retention
window; scheduler handle states are fed into the dead-handle pruner;
and every kept packet gets a write-once raw backup whose path lands on
``raw_path``. None of the post-steps can fail the sweep — a failure
there is counted, not raised.

Collectors are injected as adapters (``SurfaceAdapter`` protocol). This
slice ships two: :class:`RecordedSampleAdapter` (fixture playback, used
by tests and dry runs) and :class:`rss.RssAdapter` (public RSS/Atom).
Live browser-session adapters belong to s01 / later slices.
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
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
    from retention import prune_clip_cache
    from handle_pruning import HandlePruner
    from raw_backup import RawBackupStore
except ImportError:  # package import (s02_sweep.sweep)
    from .attribution import tag_packet
    from .snapshots import SnapshotStore
    from .retention import prune_clip_cache
    from .handle_pruning import HandlePruner
    from .raw_backup import RawBackupStore

# Task 2 wiring: s01_foundation.sessions lives in the sibling slice dir.
# Production (__main__) puts slices/ on sys.path; add it here too so
# slice tests (slice dir + src/ only) can import the same module.
try:
    from s01_foundation.sessions import (
        IsolatedSession, SessionExpired, fallback_plan)
except ImportError:
    _slices_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _slices_dir not in sys.path:
        sys.path.insert(0, _slices_dir)
    from s01_foundation.sessions import (
        IsolatedSession, SessionExpired, fallback_plan)

SURFACES = ["youtube", "instagram", "tiktok", "x", "facebook", "news",
            "reddit", "podcasts"]

# Source priority (Bushra's order, 2026-12-09 — corrects the earlier
# ranking that had news #2): source accounts first, generic internet
# last. YouTube and Instagram are where the creators live and the
# story starts; TikTok/X/Facebook are the other roster surfaces; News
# corroborates but never originates; Reddit is discovery-only;
# Podcasts are last (45% of the store for 7 admitted leads). The
# sweep polls adapters in this order, and when the 900s time budget
# or the total-item budget binds, the lowest-priority surfaces are
# the ones skipped. Stories (all surfaces) run before this order.
SURFACE_PRIORITY = list(SURFACES)
SURFACE_PRIORITY_RANK = {s: i for i, s in enumerate(SURFACE_PRIORITY)}


def surface_priority_rank(surface: str) -> int:
    """Priority rank of a surface (0 = first); unknown surfaces sort last."""
    return SURFACE_PRIORITY_RANK.get(surface, len(SURFACE_PRIORITY))


def sort_adapters_by_priority(adapters):
    """Stable sort of adapters into Bushra's source-priority order.

    Stable, so adapters of the same surface keep their built order
    (e.g. the 12 YouTube channel feeds stay in config order, and a
    comments adapter appended after its surface's feeds stays after
    them — which is what the comments dependency needs: they read
    this pass's fresh ids from the store).
    """
    return sorted(adapters,
                  key=lambda a: surface_priority_rank(
                      getattr(a, "surface", "")))

# BLOCKER 2 (2026-12-06): hard per-sweep podcast intake budget. The real
# corpus is <2% podcasts, but the live store is ~55% podcasts because 3
# podcast RSS feeds x the per-surface cap could flood a sweep with up to
# 600 episodes. 5 per sweep keeps podcast intake at corpus scale on a
# normal sweep (~100-300 packets), so social/news packets dominate.
# Shared across ALL podcast feeds in the pass, not per feed.
DEFAULT_PODCAST_MAX_PER_SWEEP = 5


@dataclass
class SweepContext:
    """What an adapter may use during one poll."""

    data_dir: str
    config: object = None  # configparser.ConfigParser
    cookie_jars: dict = field(default_factory=dict)
    now: str = ""
    dry_run: bool = False
    # Task 31: the live search terms (incl. widened terms published by
    # discovery-health) — adapters that search use these, so a dominated
    # window widens what a real search looks for.
    search_terms: list = field(default_factory=list)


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
    # Task-48 attention interval (minutes) in force for this surface
    # during the run: 20 when the surface breaks >= 25% of recent
    # stories first, 1440 when it breaks none, 90 baseline. 90 is the
    # default when no attention map is loaded.
    poll_interval_min: int = 90


def _load_attention_map(base: str) -> dict:
    """Load the persisted task-48 attention map (``attention.json``).

    Missing/malformed file -> {} (baseline pacing for every surface).
    Plain JSON only — no s05 import needed, so this runs in any context.
    """
    path = os.path.join(base, "attention.json")
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    inner = data.get("attention", data)
    return inner if isinstance(inner, dict) else {}


def _attention_interval(attention_map: dict | None, surface: str,
                        default: int = 90) -> int:
    """Poll interval (minutes) for one surface from an attention map.

    Accepts the shift_attention dict-of-dicts form and the plain
    ``{surface: minutes}`` form. Mirrors
    ``s05_spillover.attention.attention_interval_min`` (kept local so
    the runner never hard-depends on s05 at import time).
    """
    if not attention_map:
        return default
    entry = attention_map.get(surface)
    if isinstance(entry, dict):
        try:
            return int(entry.get("poll_interval_min", default))
        except (TypeError, ValueError):
            return default
    if isinstance(entry, (int, float)):
        return int(entry)
    return default


# --- Task 48 wiring: first-break ledger production -----------------------
# The attention map, apply_attention, attention.json reload and the
# pacing intervals were all built and proven — but nothing in production
# ever produced the first-break ledger or called apply_attention, so
# every surface polled at baseline 90 forever. The wiring below closes
# that gap inside the runner: the sweep itself records first-breaks
# (task 45) and recomputes attention (task 48) after every pass.
#
# The real break signal the sweep can observe is FIRST SIGHTING: a
# newly accepted primary packet whose story key has never been seen in
# the store. The surface carrying a story first earns the break; a
# surface carrying it second earns nothing (first-wins). That is the
# task-45 definition — the earliest packet that started a story — and
# it fires on live data today. The literal spike signal (a packet's
# views >= flash_multiple x its baseline_median_views, task 35) cannot
# fire yet: 0 packets and 0 roster nodes in the live store carry a
# baseline_median_views at all, so there is no baseline to break. The
# spike detector stays wired to reprioritisation as before; once
# baselines exist it is the same first-sighting check that would
# record a spiking packet's break.

# Flat-file name for the task-45 first-break ledger inside a data dir:
# a JSON list of {"platform", "story_id", "at"} records.
FIRST_BREAK_LEDGER_FILENAME = "first_breaks.json"
# Story keys keep only this many normalized-text chars (ledger stays small).
_STORY_KEY_TEXT_MAX = 160

_normalize_text_fn = None


def _normalize_text(text: str) -> str:
    """Lower-case, strip punctuation, collapse whitespace.

    s05's normalize_text when importable; a local equivalent otherwise
    (same contract, so story keys stay stable either way). The import is
    attempted once and cached on the module.
    """
    global _normalize_text_fn
    if _normalize_text_fn is None:
        try:
            from s05_spillover.textutil import normalize_text as _nt
            _normalize_text_fn = _nt
        except ImportError:
            slices_dir = os.path.dirname(os.path.dirname(
                os.path.abspath(__file__)))
            if slices_dir not in sys.path:
                sys.path.insert(0, slices_dir)
            try:
                from s05_spillover.textutil import normalize_text as _nt
                _normalize_text_fn = _nt
            except ImportError:
                import re as _re
                import string as _string
                _punct = str.maketrans("", "", _string.punctuation)
                _ws = _re.compile(r"\s+")

                def _fallback(t: str) -> str:
                    return _ws.sub(
                        " ", (t or "").lower().translate(_punct)).strip()

                _normalize_text_fn = _fallback
    return _normalize_text_fn(text or "")


def _story_key(packet) -> str:
    """Stable story identity for first-break recording.

    ``creator_handle`` + normalized text (first 160 chars); the packet_id
    when the text is empty. Works on AssetPacket objects and on stored
    dict rows (the backfill reads raw JSONL rows). The platform is
    deliberately NOT part of the key: the same story carried by a second
    surface must map to the same key, so only its first carrier earns
    the break (task 45: one entry per traced story).
    """
    if isinstance(packet, dict):
        creator = packet.get("creator_handle") or ""
        text = packet.get("text") or ""
        packet_id = packet.get("packet_id") or ""
    else:
        creator = getattr(packet, "creator_handle", "") or ""
        text = getattr(packet, "text", "") or ""
        packet_id = getattr(packet, "packet_id", "") or ""
    creator = creator.strip().lstrip("@").lower()
    norm = _normalize_text(text)
    if norm:
        return f"{creator}|{norm[:_STORY_KEY_TEXT_MAX]}"
    return f"id:{packet_id}"


def _parseable_ts(value) -> bool:
    """True when `value` parses as ISO-8601 (the backfill only keeps
    entries it can place in time, so the 7-day attention window stays
    honest)."""
    if not value or not isinstance(value, str):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return False
    return True


def _origin_trace_fns():
    """(record_first_break, load_ledger, save_ledger) from s05, or local
    equivalents with identical semantics when s05 is not importable
    (same pattern as apply_attention's slices-dir fallback)."""
    try:
        from s05_spillover.origin_trace import (
            load_ledger, record_first_break, save_ledger)
        return record_first_break, load_ledger, save_ledger
    except ImportError:
        slices_dir = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        if slices_dir not in sys.path:
            sys.path.insert(0, slices_dir)
        try:
            from s05_spillover.origin_trace import (
                load_ledger, record_first_break, save_ledger)
            return record_first_break, load_ledger, save_ledger
        except ImportError:
            pass

    def _local_record(ledger, platform, story_id, at):
        entry = {"platform": platform, "story_id": story_id, "at": at}
        if entry in ledger:
            return ledger
        return ledger + [entry]

    def _local_load(path):
        if not os.path.exists(path):
            return []
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return []
        return data if isinstance(data, list) else []

    def _local_save(path, ledger):
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(ledger, f, ensure_ascii=False, indent=2)

    return _local_record, _local_load, _local_save


@dataclass
class SweepReport:
    started_at: str
    finished_at: str
    outcomes: list[SurfaceOutcome] = field(default_factory=list)
    total_packets: int = 0
    blocked: int = 0
    duplicates: int = 0  # packets already in the store, skipped, not re-stored
    pruned_clips: int = 0  # task 15: clip-cache files deleted this pass
    pruned_handles: list[str] = field(default_factory=list)  # task 19
    raw_backups: int = 0  # task 20: raw backups stored this pass
    raw_backup_errors: int = 0  # task 20: backup failures (packet kept anyway)
    fallbacks: list[str] = field(default_factory=list)  # task 2: surfaces
    # that fell back to an unauthenticated plan after session expiry
    # Task 31: the search terms this pass's searches used.
    search_terms: list = field(default_factory=list)
    # Task 24: discovery-cycle allocation (40% reservation).
    discovery_core: int = 0
    discovery_rising: int = 0
    discovery_reserved_unused: int = 0
    discovery_status: str = ""
    # Task 35: spike re-prioritisations applied mid-pass, each a dict
    # {surface, handle, fan_out, new_order}.
    spike_reprioritisations: list = field(default_factory=list)
    # Task 48: first-break ledger entries recorded this pass, entries
    # backfilled from store history, and the attention status after
    # apply_attention ran at the end of the pass ("applied" or
    # "failed: ..."). Attention never fails the sweep.
    first_breaks_recorded: int = 0
    first_breaks_backfilled: int = 0
    attention_status: str = ""
    # BLOCKER 2: podcast intake cap accounting for this pass — packets
    # accepted from the podcasts surface, the cap in force, and packets
    # returned by podcast adapters that the cap cut off before storage.
    podcast_packets: int = 0
    podcast_cap: int = 0
    podcast_dropped_by_cap: int = 0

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
                 time_budget_s: float = 900,
                 attention_map: dict | None = None,
                 session=None, session_expired=None,
                 fallback_adapters: dict | None = None,
                 scheduler=None, handle_states: list | None = None,
                 clip_cache_dir: str | None = None,
                 retention_days: int | None = None,
                 raw_backup: bool = True,
                 podcast_max_items_per_sweep: int | None = None):
        from mittified_monitor.core.models import data_dir

        self.base = base or data_dir()
        self.config = config
        # BLOCKER 2: hard per-sweep podcast intake budget (shared across
        # all podcast feeds in the pass). Explicit arg wins, else
        # [sweep] podcast_max_items_per_sweep from config, else the
        # module default. 0 = no podcast packets at all.
        self.podcast_max_items_per_sweep = self._resolve_podcast_cap(
            podcast_max_items_per_sweep)
        self.max_items_per_surface = max_items_per_surface
        self.max_items_total = max_items_total
        self.time_budget_s = time_budget_s
        # Task 2 wiring: ``session`` is the IsolatedSession whose expiry
        # triggers the fallback; ``session_expired`` is an optional
        # pre-poll predicate (surface -> bool); ``fallback_adapters``
        # maps a surface to the unauthenticated adapter that replaces
        # the login-gated one when its session expires.
        self.session = session
        self.session_expired = session_expired
        self.fallback_adapters = dict(fallback_adapters or {})
        # Task 19 wiring: ``scheduler`` is a CycleScheduler whose states
        # are fed into the dead-handle pruner after each pass; explicit
        # ``handle_states`` win over scheduler.load_states().
        self.scheduler = scheduler
        self._handle_states = handle_states
        # Task 15 wiring: clip caches live in <base>/clip_cache unless
        # told otherwise; the window comes from [retention]
        # clip_cache_days (default 30) unless overridden.
        self._clip_cache_dir = clip_cache_dir or os.path.join(
            self.base, "clip_cache")
        self._retention_days = self._resolve_retention_days(retention_days)
        # Task 20 wiring: every kept packet gets a write-once raw backup.
        self._raw_backup_enabled = raw_backup
        self._raw_backups = (RawBackupStore(self.base)
                             if raw_backup else None)
        # Task 48 wiring: an explicit map wins; otherwise reload the map
        # a previous run persisted to <base>/attention.json, so a surface
        # that earned fast polling keeps it until the ledger changes.
        self.attention_map: dict = (
            dict(attention_map) if attention_map is not None
            else _load_attention_map(self.base)
        )
        self._packets = JsonlStore("packets", self.base)
        self._blocked = JsonlStore("blocked", self.base)
        self._snapshots = SnapshotStore(self.base)

    def poll_interval_min(self, surface: str) -> int:
        """Poll interval (minutes) currently in force for ``surface``."""
        return _attention_interval(self.attention_map, surface)

    def apply_attention(self, ledger: list[dict],
                        window_days: int = 7) -> dict:
        """Compute the task-48 attention map from a first-break ledger
        and apply it to this runner (persisted to ``attention.json``).

        ``ledger`` is the task-45 first-break ledger: a list of
        ``{"platform", "story_id", "at"}`` records. A surface breaking
        >= 25% of recent stories first earns a 20-minute interval; a
        surface breaking none is backed off to 1440 minutes. The map is
        returned, stored on the runner, and written to disk so the next
        runner on this data dir picks it up without a ledger.
        """
        try:
            from s05_spillover.attention import save_attention, shift_attention
        except ImportError:  # slice dir not on sys.path (s02 test context)
            slices_dir = os.path.dirname(os.path.dirname(
                os.path.abspath(__file__)))
            if slices_dir not in sys.path:
                sys.path.insert(0, slices_dir)
            from s05_spillover.attention import save_attention, shift_attention
        attention_map = shift_attention(ledger, window_days=window_days)
        self.attention_map = attention_map
        save_attention(os.path.join(self.base, "attention.json"),
                       attention_map)
        return attention_map

    def _load_first_break_ledger(self) -> list[dict]:
        """Load <base>/first_breaks.json (task-45 ledger); [] when
        missing or malformed."""
        _, load_ledger, _ = _origin_trace_fns()
        return load_ledger(os.path.join(
            self.base, FIRST_BREAK_LEDGER_FILENAME))

    def _save_first_break_ledger(self, ledger: list[dict]) -> None:
        _, _, save_ledger = _origin_trace_fns()
        save_ledger(os.path.join(self.base, FIRST_BREAK_LEDGER_FILENAME),
                    ledger)

    def _append_first_break(self, ledger: list[dict], platform: str,
                            story_id: str, at: str) -> None:
        """Append one entry via task-45 record_first_break (in place;
        exact-duplicate entries are ignored by it)."""
        record_first_break, _, _ = _origin_trace_fns()
        updated = record_first_break(ledger, platform, story_id, at)
        if updated is not ledger:
            ledger[:] = updated

    def _backfill_first_breaks(self, ledger: list[dict],
                               store_rows: list[dict]) -> int:
        """Merge history into the ledger: earliest packet per story key.

        One entry per story, platform/at from the earliest stored packet
        (captured_at — real history time, so the 7-day attention window
        ages old breaks out on its own). Keys already in the ledger are
        untouched (first-wins), so this is a no-op after the first wired
        run. Rows without a parseable captured_at are skipped: an entry
        that cannot be placed in time would pollute the window.
        Returns the number of entries added.
        """
        known = {e.get("story_id") for e in ledger if isinstance(e, dict)}
        earliest: dict[str, dict] = {}
        for row in store_rows:
            if not isinstance(row, dict):
                continue
            if (row.get("kind") or "") == "comment":
                continue
            key = _story_key(row)
            if key in known:
                continue
            at = (row.get("captured_at") or "").strip()
            if not _parseable_ts(at):
                continue
            prev = earliest.get(key)
            if prev is None or at < prev["at"]:
                earliest[key] = {"platform": row.get("platform") or "",
                                 "story_id": key, "at": at}
        added = 0
        for key in sorted(earliest):
            entry = earliest[key]
            self._append_first_break(ledger, entry["platform"],
                                     entry["story_id"], entry["at"])
            added += 1
        return added

    def _record_first_breaks(self, accepted_now, ledger: list[dict],
                             seen_keys: set, now: str) -> int:
        """Record first-breaks for newly accepted primary packets.

        A packet breaks a story when its story key has never been seen
        in the store: the surface carrying it first earns the break, at
        the sweep time. Comments never break stories (they ride on a
        parent packet's story). First-wins: a key already seen — in this
        pass or any earlier run — records nothing, so a surface carrying
        a story second earns no credit for it. Returns entries added.
        """
        recorded = 0
        for packet in accepted_now or []:
            if (getattr(packet, "kind", "") or "") == "comment":
                continue
            key = _story_key(packet)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            self._append_first_break(
                ledger, getattr(packet, "platform", "") or "", key, now)
            recorded += 1
        return recorded

    def _resolve_podcast_cap(self, override: int | None) -> int:
        """BLOCKER 2: the per-sweep podcast intake budget in force.

        Explicit constructor arg wins; else ``[sweep]
        podcast_max_items_per_sweep`` from the config in force (which
        ``_resolve_config`` loads from ``<base>/config.ini`` when no
        config was injected — so the production entry point picks the
        key up with no code change there); else the module default.
        Negative values clamp to 0 (podcasts off)."""
        if override is not None:
            try:
                return max(0, int(override))
            except (TypeError, ValueError):
                return DEFAULT_PODCAST_MAX_PER_SWEEP
        cfg = self._resolve_config()
        if cfg is not None:
            try:
                return max(0, cfg.getint(
                    "sweep", "podcast_max_items_per_sweep",
                    fallback=DEFAULT_PODCAST_MAX_PER_SWEEP))
            except Exception:
                pass
        return DEFAULT_PODCAST_MAX_PER_SWEEP

    def _surface_cap(self, surface: str) -> int:
        """Per-surface item cap, scaled by the surface's budget share.

        Without an attention map this is ``max_items_per_surface``.
        With one, the cap scales with budget share (shares sum to 1.0
        across the map's surfaces), so a fast-breaking surface gets a
        bigger slice of the sweep: ``cap = round(base * share * n)``,
        at least 1. The total-item budget still caps the whole run.
        """
        if not self.attention_map:
            return self.max_items_per_surface
        entry = self.attention_map.get(surface)
        share = 0.0
        if isinstance(entry, dict):
            try:
                share = float(entry.get("budget_share", 0.0))
            except (TypeError, ValueError):
                share = 0.0
        if share <= 0:
            return 1
        return max(1, round(
            self.max_items_per_surface * share * len(self.attention_map)))

    # --- Pillar 1 wiring helpers (tasks 2, 15, 19, 20) -------------------

    def _resolve_retention_days(self, override: int | None) -> int:
        """Task 15: retention window from config, else the 30-day default."""
        if override is not None:
            return int(override)
        try:
            return self.config.getint("retention", "clip_cache_days")
        except Exception:
            return 30

    def _dead_handle_limit(self) -> int:
        """Task 19: zero-cycle limit from config, else the SOP default 3."""
        try:
            return self.config.getint("thresholds",
                                      "dead_handle_zero_cycles")
        except Exception:
            return 3

    @staticmethod
    def _parse_now(now: str | None):
        """ISO timestamp -> aware datetime (None when unparseable)."""
        if not now:
            return None
        try:
            parsed = datetime.fromisoformat(now)
        except (TypeError, ValueError):
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    def _fallback_plan(self, surface: str) -> dict:
        """Task 2: the unauthenticated plan for an expired session.

        Prefers the session's own ``expired_fallback`` when a session
        is attached; otherwise the module-level ``fallback_plan`` with
        the same keys filled in.
        """
        if self.session is not None:
            return self.session.expired_fallback(surface)
        plan = dict(fallback_plan(surface))
        plan.setdefault("platform", surface)
        plan.setdefault("session_expired", True)
        return plan

    def _session_expired_now(self, surface: str) -> bool:
        """True when the pre-poll expiry predicate flags ``surface``."""
        if self.session_expired is None:
            return False
        try:
            return bool(self.session_expired(surface))
        except Exception:
            return False

    def _run_fallback(self, adapter, ctx, report, t0, how):
        """Switch one expired surface to its unauthenticated fallback.

        Returns ``(packets, note)`` — ``packets`` is None when the
        outcome was already recorded (no fallback adapter configured,
        or the fallback poll itself failed), in which case the caller
        must not append a second outcome for this surface.
        """
        surface = adapter.surface
        plan = self._fallback_plan(surface)
        report.fallbacks.append(surface)
        note = (f"session expired ({how}); fell back to unauthenticated "
                f"{plan.get('mode')} (no login)")
        fallback = self.fallback_adapters.get(surface)
        if fallback is None:
            report.outcomes.append(SurfaceOutcome(
                surface=surface, status="ok", packets=0,
                reason=note + " — no fallback adapter configured",
                seconds=time.monotonic() - t0))
            return None, ""
        try:
            packets = fallback.poll(ctx)
        except Exception as exc:
            report.outcomes.append(SurfaceOutcome(
                surface=surface, status="failed",
                reason=(note + "; fallback poll failed: "
                        f"{type(exc).__name__}: {exc}"),
                seconds=time.monotonic() - t0))
            return None, ""
        return packets, note

    def _poll_with_fallback(self, adapter, ctx, report, t0):
        """Poll one adapter, honouring session expiry (task 2).

        A pre-poll expiry flag or a ``SessionExpired`` raised mid-poll
        both route to :meth:`_run_fallback`; any other exception fails
        the surface (task 6 independence: the rest of the sweep runs).
        Returns ``(packets, fallback_note)``; ``packets`` is None when
        the outcome was already recorded.
        """
        surface = adapter.surface
        if self._session_expired_now(surface):
            return self._run_fallback(adapter, ctx, report, t0,
                                      "pre-poll check")
        try:
            return adapter.poll(ctx), ""
        except SessionExpired:
            return self._run_fallback(adapter, ctx, report, t0,
                                      "expired mid-poll")
        except Exception as exc:  # surface independence: never stall
            report.outcomes.append(SurfaceOutcome(
                surface=surface, status="failed",
                reason=f"{type(exc).__name__}: {exc}",
                seconds=time.monotonic() - t0))
            return None, ""

    def _accept_packets(self, packets, cap, report, seen_ids, total, now):
        """Tag, snapshot, raw-backup (task 20) and store one poll's packets.

        Returns ``(accepted, total, accepted_packets)``. Attribution
        failures go to ``blocked.jsonl``; already-stored ids count as
        duplicates and are never re-stored (tasks 13/18).
        """
        accepted = 0
        accepted_packets = []
        for packet in packets[:cap]:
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
            self._store_raw_backup(packet, report, now)
            self._packets.append(to_dict(packet))
            if packet.packet_id:
                seen_ids.add(packet.packet_id)
            accepted += 1
            total += 1
            accepted_packets.append(packet)
        return accepted, total, accepted_packets

    def _store_raw_backup(self, packet, report, now):
        """Task 20: write-once raw backup of the packet bytes as received.

        The canonical packet JSON is stored under ``<base>/raw/`` with a
        sha256 manifest entry; ``packet.raw_path`` points at it, so the
        stored row carries its own backup location. A backup failure
        never loses the packet — it is counted, not raised.
        """
        if not self._raw_backup_enabled or not packet.packet_id:
            return
        try:
            raw = json.dumps(to_dict(packet),
                             ensure_ascii=False).encode("utf-8")
            packet.raw_path = self._raw_backups.store(
                packet.packet_id, raw, ext=".json", now=now)
            report.raw_backups += 1
        except FileExistsError:
            # Write-once store already holds this packet's bytes (e.g. a
            # crash between backup and append on an earlier pass): the
            # backup exists and verifies; nothing to re-store.
            pass
        except Exception:
            report.raw_backup_errors += 1

    def _post_sweep(self, report, now):
        """Post-pass wiring (tasks 15, 19). Never fails the sweep."""
        # Task 15 — prune raw clip caches on the retention window.
        try:
            result = prune_clip_cache(
                self._clip_cache_dir, self._retention_days,
                now=self._parse_now(now))
            report.pruned_clips = len(result["deleted"])
        except Exception:
            report.pruned_clips = 0
        # Task 19 — feed scheduler states into the dead-handle pruner.
        if self.scheduler is None:
            return
        try:
            states = (list(self._handle_states)
                      if self._handle_states is not None
                      else self.scheduler.load_states())
            if not states:
                return
            activity = {o.surface: o.packets for o in report.outcomes}
            dt_now = self._parse_now(now)
            for state in states:
                self.scheduler.record_outcome(
                    state, activity.get(state.surface, 0),
                    state.mentions_in_window, now=dt_now)
            kept, pruned = HandlePruner(
                base=self.base,
                zero_cycle_limit=self._dead_handle_limit()).prune(
                    states, now=now)
            self.scheduler.save_states(kept)
            report.pruned_handles = [s.handle for s in pruned]
        except Exception:
            report.pruned_handles = []

    # --- Pillar 2 wiring helpers (tasks 24, 31, 35) -----------------------

    def _resolve_config(self):
        """The config in force for this runner: the injected one, else
        <base>/config.ini when it exists. Never creates a file — a missing
        config just means defaults apply."""
        if self.config is not None:
            return self.config
        path = os.path.join(self.base, "config.ini")
        if not os.path.exists(path):
            return None
        try:
            from s02_sweep.config import load_config
        except ImportError:
            try:
                from config import load_config
            except ImportError:
                return None
        try:
            return load_config(path)
        except Exception:
            return None

    def _resolve_search_terms(self) -> list[str]:
        """Task 31: the live search terms — the `[search] terms` key in
        the operator's config.ini, which is where discovery-health
        publishes widened terms. [] when no terms are configured."""
        cfg = self._resolve_config()
        if cfg is None:
            return []
        try:
            from s02_sweep.config import cfg_list
        except ImportError:
            try:
                from config import cfg_list
            except ImportError:
                return []
        try:
            return cfg_list(cfg, "search", "terms")
        except Exception:
            return []

    def _discovery_slots(self) -> int:
        """Task 24: candidates one discovery cycle may queue (default 10).
        Operators may set `[sweep] discovery_slots` in config.ini."""
        cfg = self._resolve_config()
        if cfg is not None:
            try:
                return max(0, cfg.getint("sweep", "discovery_slots",
                                         fallback=10))
            except Exception:
                pass
        return 10

    def _flash_multiple(self) -> float:
        """Task 35: the spike bar — views at/above this multiple of the
        channel's own baseline median count as a spike (config
        `[thresholds] flash_velocity_multiple`, default 3.0)."""
        cfg = self._resolve_config()
        if cfg is not None:
            try:
                return float(cfg.getfloat(
                    "thresholds", "flash_velocity_multiple", fallback=3.0))
            except Exception:
                pass
        return 3.0

    @staticmethod
    def _detect_spike(packets, flash_multiple: float):
        """Task 35: the first spike packet in `packets` — views at/above
        `flash_multiple` x the packet's baseline median — as
        (surface, creator_handle), or None when nothing spikes."""
        for packet in packets or []:
            metrics = getattr(packet, "metrics", {}) or {}
            if not isinstance(metrics, dict):
                continue
            views = metrics.get("views") or 0
            baseline = metrics.get("baseline_median_views") or 0
            if views > 0 and baseline > 0 and views >= flash_multiple * baseline:
                handle = (getattr(packet, "creator_handle", "") or "").strip()
                surface = (getattr(packet, "platform", "") or "").strip()
                if handle and surface:
                    return surface, handle
        return None

    def _load_alias_index(self):
        """Task 35: AliasIndex over the graph roster in <base>/graph_state
        (s03 stage output), or None when the s04 module or the roster is
        unavailable — the sweep then polls in configured order."""
        try:
            from s04_recruitment.recruitment.aliases import (
                AliasIndex, reprioritise_surfaces)
        except ImportError:
            try:
                from recruitment.aliases import (
                    AliasIndex, reprioritise_surfaces)
            except ImportError:
                return None, None
        try:
            from mittified_monitor.core.models import GraphNode, from_dict
            rows = JsonlStore("graph_state", base=self.base).read_all()
            snapshots = [r for r in rows if r.get("type") == "snapshot"]
            if snapshots:
                node_rows = [n for n in snapshots[-1].get("nodes", [])
                             if isinstance(n, dict)]
            else:
                node_rows = [r for r in rows if isinstance(r, dict)
                             and r.get("canonical_name")]
            index = AliasIndex()
            for row in node_rows:
                index.register(from_dict(GraphNode, row))
            return index, reprioritise_surfaces
        except Exception:
            return None, None

    def _apply_spike_reprioritisation(self, accepted_now, pending, idx,
                                      report):
        """Task 35: on a spike packet, fan out through the alias index and
        move the linked surfaces to the front of the still-pending queue
        (spiked surface first). Records the reorder on the report; a
        missing alias index or an unresolvable handle leaves the order
        untouched — never a failure, never a silent reorder."""
        spike = self._detect_spike(accepted_now, self._flash_multiple())
        if spike is None:
            return
        surface, handle = spike
        index, reprioritise = self._load_alias_index()
        if index is None:
            return
        node_id = index.resolve(surface, handle)
        if node_id is None:
            return
        fan_out = index.fan_out(node_id, surface)
        if not fan_out:
            return
        remaining = [a.surface for a in pending[idx:]]
        new_order = reprioritise(fan_out, remaining)
        if new_order == remaining:
            return
        order_map = {s: i for i, s in enumerate(new_order)}
        pending[idx:] = sorted(pending[idx:],
                               key=lambda a: order_map.get(a.surface, len(new_order)))
        report.spike_reprioritisations.append({
            "surface": surface,
            "handle": handle,
            "fan_out": fan_out,
            "new_order": [a.surface for a in pending[idx:]],
        })

    def _run_discovery_cycle(self, accepted_packets, report, now):
        """Task 24: run the s03 discovery cycle over this pass's accepted
        packets and record the allocation on the report. When the s03
        module is not importable (slice test context) or nothing was
        accepted, the cycle is skipped and the reason recorded — the
        sweep itself never fails for it."""
        if not accepted_packets:
            report.discovery_status = "skipped: no packets accepted"
            return
        try:
            from s03_graph.discovery import run_discovery_cycle
        except ImportError:
            try:
                from discovery import run_discovery_cycle
            except ImportError:
                report.discovery_status = (
                    "skipped: s03_graph.discovery not importable")
                return
        try:
            nodes = []
            rows = JsonlStore("graph_state", base=self.base).read_all()
            snapshots = [r for r in rows if r.get("type") == "snapshot"]
            if snapshots:
                nodes = [n for n in snapshots[-1].get("nodes", [])
                         if isinstance(n, dict)]
            result = run_discovery_cycle(
                accepted_packets,
                total_slots=self._discovery_slots(),
                base=self.base,
                graph_nodes=nodes,
                now=now,
            )
        except Exception as exc:  # discovery never fails the sweep
            report.discovery_status = f"failed: {type(exc).__name__}: {exc}"
            return
        report.discovery_core = result["core_queued"]
        report.discovery_rising = result["rising_queued"]
        report.discovery_reserved_unused = result["reserved_unused"]
        report.discovery_status = (
            f"queued core={result['core_queued']} "
            f"rising={result['rising_queued']} "
            f"reserved_unused={result['reserved_unused']}")

    def run(self, adapters: list[SurfaceAdapter],
            now: str | None = None) -> SweepReport:
        now = now or utcnow()
        started = time.monotonic()
        started_at = now
        report = SweepReport(started_at=started_at, finished_at=started_at)
        # Task 31: the live search terms (incl. widened terms published by
        # discovery-health) ride in the context, so every adapter that
        # searches uses them; the report records what this pass used.
        search_terms = self._resolve_search_terms()
        report.search_terms = list(search_terms)
        ctx = SweepContext(data_dir=self.base, config=self.config, now=now,
                           search_terms=list(search_terms))
        # Defect 1 fix (tasks 13/18): a repeat pass must never re-store a
        # packet already in the store. Load known ids once, skip matches.
        _store_rows = self._packets.read_all()
        seen_ids = {r.get("packet_id") for r in _store_rows
                    if r.get("packet_id")}
        # Task 48: load the first-break ledger, seed the seen-story set
        # from the store, and backfill breaks from history (earliest
        # packet per story key) so attention reflects real history from
        # the first wired run instead of starting from zero.
        ledger = self._load_first_break_ledger()
        seen_keys = set()
        for _row in _store_rows:
            if isinstance(_row, dict) and (_row.get("kind") or "") != "comment":
                seen_keys.add(_story_key(_row))
        seen_keys |= {e.get("story_id") for e in ledger
                      if isinstance(e, dict) and e.get("story_id")}
        report.first_breaks_backfilled = self._backfill_first_breaks(
            ledger, _store_rows)
        seen_sources: set[tuple] = set()
        total = 0
        accepted_packets = []
        # BLOCKER 2: podcast intake budget shared across every podcast
        # feed in this pass — the cap binds the whole surface, not one
        # adapter, so 3 podcast RSS feeds cannot flood the store.
        podcast_accepted = 0
        report.podcast_cap = self.podcast_max_items_per_sweep
        # Source priority (Bushra, 2026-12-09) + Task 48: adapters run
        # in priority order — the sort key is (stories-first, surface
        # rank, attention interval), so a binding time/total budget
        # cuts the lowest-priority surfaces, never a higher one, and
        # an attention map can no longer pull a low-priority surface
        # ahead of a higher-priority one (it used to sort by interval
        # alone). The interval is only the tiebreak within a surface;
        # adapters of one surface share an interval, so it is
        # effectively a stable no-op there. Stories adapters always
        # stay first as a block (they are ephemeral); the caller
        # (__main__) orders the stories block by the same priority.
        adapters = sorted(
            adapters,
            key=lambda a: (0 if getattr(a, "stories_first", False) else 1,
                           surface_priority_rank(
                               getattr(a, "surface", "")),
                           self.poll_interval_min(a.surface)))
        # Task 35: pending is a mutable queue, not a fixed for-loop, so a
        # spike detected mid-pass can re-prioritise the surfaces still to
        # poll (linked surfaces jump to the front, spiked surface first).
        pending = list(adapters)
        idx = 0
        while idx < len(pending):
            adapter = pending[idx]
            idx += 1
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
            packets, fallback_note = self._poll_with_fallback(
                adapter, ctx, report, t0)
            if packets is None:
                continue  # outcome already recorded (failed / expired)
            # BLOCKER 2: the podcast cap binds on top of the per-surface
            # cap and the total budget — a podcast adapter's poll is
            # truncated to whatever podcast budget this pass has left.
            # Packets past the cap slice are counted as dropped by the
            # cap (never examined, never stored); the scoring receipt
            # rule is untouched — capped-out episodes simply never enter
            # the store, they are not scored differently.
            cap = self._surface_cap(surface)
            if surface == "podcasts":
                remaining = max(
                    0, self.podcast_max_items_per_sweep - podcast_accepted)
                cap = min(cap, remaining)
                report.podcast_dropped_by_cap += max(
                    0, len(packets) - cap)
            accepted, total, accepted_now = self._accept_packets(
                packets, cap, report, seen_ids,
                total, now)
            if surface == "podcasts":
                podcast_accepted += accepted
            accepted_packets.extend(accepted_now)
            # Task 48: newly accepted packets may break stories — record
            # first-breaks for any story key this sweep sees first.
            report.first_breaks_recorded += self._record_first_breaks(
                accepted_now, ledger, seen_keys, now)
            report.outcomes.append(SurfaceOutcome(
                surface=surface, status="ok", packets=accepted,
                reason=fallback_note,
                seconds=time.monotonic() - t0))
            # Task 35: a spike on this surface re-prioritises the
            # surfaces still to poll (linked surfaces first).
            if accepted_now and idx < len(pending):
                self._apply_spike_reprioritisation(
                    accepted_now, pending, idx, report)
        # Task 24: the discovery cycle runs on this pass's accepted
        # packets — the 40% reservation is honoured per cycle, and the
        # allocated candidates are queued for monitoring.
        self._run_discovery_cycle(accepted_packets, report, now)
        self._post_sweep(report, now)
        report.total_packets = total
        report.podcast_packets = podcast_accepted
        # Task 48 proof surface: every outcome carries the attention
        # interval that was in force for its surface during this run.
        for outcome in report.outcomes:
            outcome.poll_interval_min = self.poll_interval_min(outcome.surface)
        # Task 48: persist the ledger when it changed and recompute the
        # attention map from it — after every sweep, so the 7-day window
        # decays even when nothing new broke. The outcomes above keep
        # the intervals that were in force during THIS run; the new map
        # applies from the NEXT run. Attention never fails the sweep:
        # a failure is recorded on the report, not raised.
        try:
            if (report.first_breaks_recorded
                    or report.first_breaks_backfilled):
                self._save_first_break_ledger(ledger)
            self.apply_attention(ledger)
            report.attention_status = "applied"
        except Exception as exc:  # noqa: BLE001 — attention is advisory
            report.attention_status = (
                f"failed: {type(exc).__name__}: {exc}")
        report.finished_at = utcnow()
        return report
