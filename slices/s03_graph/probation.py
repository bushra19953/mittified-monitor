"""Probation watchlist — tasks 29 and 30.

Task 29: a rising Desi creator outside the 1,368-entity roster goes onto a
14-day probation watchlist when their view-to-subscriber ratio spikes.
Task 30: they graduate into the active Tier-1 watchlist automatically after
two INDEPENDENT velocity spikes, and are demoted if five uploads stay below
their channel median.

"Independent" is defined in code so it cannot drift: two spikes count only
when they are on different videos AND at least 24 hours apart. A single
video spiking twice is one spike.

Persistence is append-only JSONL through core.store ("probation_state"),
one snapshot record per save; load takes the latest snapshot.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

from mittified_monitor.core.models import utcnow
from mittified_monitor.core.store import JsonlStore

from .baselines import Baseline

# --- task 29 -------------------------------------------------------------------
PROBATION_DAYS = 14
# Views at/above this multiple of subscriber count count as a spike.
# A 15k-sub creator at 120k views scores 8.0 — far above this bar.
VIEW_TO_SUB_SPIKE = 1.0
# Task 29 covers Desi creators only (Pakistan / India). Region is matched
# case-insensitively against codes and full names; anything else — including
# an unknown/unspecified region — is NOT placed.
DESI_REGIONS = {"pk", "in", "pakistan", "india", "pk/in", "in/pk"}
# Task 26 (MAD): an upload this many MADs below the channel median counts
# as a SEVERE flop and counts double toward the demotion streak.
SEVERE_BELOW_MEDIAN_Z = -2.0

# --- task 30 -------------------------------------------------------------------
GRADUATION_SPIKES = 2
# Minimum gap between two spikes for them to count as independent.
SPIKE_INDEPENDENCE_HOURS = 24.0
# Consecutive sub-median uploads before demotion.
DEMOTION_STREAK = 5

STORE_NAME = "probation_state"


def _parse_ts(ts: str) -> datetime:
    if not ts:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def view_to_sub_ratio(views: int, subscribers: int) -> float:
    """Views divided by subscribers; 0.0 when the count is unknown/zero."""
    if subscribers <= 0:
        return 0.0
    return views / subscribers


@dataclass
class ProbationEntry:
    """One creator on the 14-day probation watchlist."""

    node_id: str
    started_at: str
    expires_at: str
    spike_video_ids: list = field(default_factory=list)
    spike_times: list = field(default_factory=list)
    sub_median_streak: int = 0
    status: str = "probation"  # probation | graduated | demoted | expired
    region: str = ""  # Desi qualifier recorded at placement (PK | IN | ...)

    def independent_spikes(self) -> int:
        return len(self.spike_video_ids)


def is_desi_region(region: str | None) -> bool:
    """True only for a Desi (Pakistan / India) region qualifier."""
    if not region:
        return False
    return region.strip().lower() in DESI_REGIONS


class ProbationWatchlist:
    """In-memory probation watchlist with JSONL snapshot persistence."""

    def __init__(self) -> None:
        self.entries: dict[str, ProbationEntry] = {}

    # -- task 29: placement ------------------------------------------------------
    def place(self, node_id: str, views: int, subscribers: int,
              in_roster: bool, at: str | None = None,
              region: str | None = None) -> ProbationEntry | None:
        """Place a creator on probation when their view-to-subscriber ratio
        spikes. Returns the entry, or None when the ratio does not spike,
        the creator is already on the roster (task 29 covers outsiders
        only), an entry already exists, or the creator is not a Desi
        (PK/IN) creator — `region` must name Pakistan or India, and an
        unknown/unspecified region never places."""
        at = at or utcnow()
        if in_roster or node_id in self.entries:
            return self.entries.get(node_id)
        if not is_desi_region(region):
            return None
        if view_to_sub_ratio(views, subscribers) < VIEW_TO_SUB_SPIKE:
            return None
        started = _parse_ts(at)
        entry = ProbationEntry(
            node_id=node_id,
            started_at=at,
            expires_at=(started + timedelta(days=PROBATION_DAYS)).isoformat(timespec="seconds"),
            region=(region or "").strip(),
        )
        self.entries[node_id] = entry
        return entry

    # -- task 30: graduation -------------------------------------------------------
    def record_spike(self, node_id: str, video_id: str, at: str | None = None) -> str:
        """Record one velocity spike. Returns "graduated" once two
        independent spikes are banked (different video, >= 24h apart),
        "probation" while still collecting, or "unknown" for a node that
        is not on the watchlist. A repeat spike on the same video, or a
        second spike inside 24h, does NOT count as independent."""
        at = at or utcnow()
        entry = self.entries.get(node_id)
        if entry is None or entry.status != "probation":
            return "unknown"
        if video_id in entry.spike_video_ids:
            return "probation"
        if entry.spike_times:
            gap = (_parse_ts(at) - _parse_ts(entry.spike_times[-1])).total_seconds() / 3600.0
            if gap < SPIKE_INDEPENDENCE_HOURS:
                return "probation"
        entry.spike_video_ids.append(video_id)
        entry.spike_times.append(at)
        if len(entry.spike_video_ids) >= GRADUATION_SPIKES:
            entry.status = "graduated"
            return "graduated"
        return "probation"

    # -- task 30: demotion ---------------------------------------------------------
    def record_upload(self, node_id: str, views: float, baseline_median_views: float,
                      baseline: Baseline | None = None) -> str:
        """Score one upload against the channel median. Five consecutive
        sub-median uploads demote the creator. An at/above-median upload
        resets the streak. Returns the entry status, or "unknown".

        Task 26 (MAD): when `baseline` (a s03 `Baseline` with median +
        MAD) is given, an upload more than 2 MADs below the median
        (robust z-score <= -2.0) is a SEVERE flop and counts double
        toward the streak — so the same median with a tight MAD demotes
        faster than with a wide MAD. Without a baseline the plain
        sub-median rule applies."""
        entry = self.entries.get(node_id)
        if entry is None or entry.status != "probation":
            return "unknown"
        if baseline_median_views > 0 and views < baseline_median_views:
            step = 1
            if baseline is not None and baseline.robust_zscore(views) <= SEVERE_BELOW_MEDIAN_Z:
                step = 2
            entry.sub_median_streak += step
        else:
            entry.sub_median_streak = 0
        if entry.sub_median_streak >= DEMOTION_STREAK:
            entry.status = "demoted"
            return "demoted"
        return "probation"

    # -- expiry ----------------------------------------------------------------------
    def expire(self, now: str | None = None) -> list[str]:
        """Mark entries past their 14-day window as expired. Returns the
        expired node ids. Graduation/demotion already close an entry, so
        expiry only touches entries still in probation."""
        now = now or utcnow()
        expired = []
        for entry in self.entries.values():
            if entry.status == "probation" and _parse_ts(now) >= _parse_ts(entry.expires_at):
                entry.status = "expired"
                expired.append(entry.node_id)
        return expired

    def active(self) -> list[ProbationEntry]:
        return [e for e in self.entries.values() if e.status == "probation"]

    # -- persistence (append-only JSONL snapshots) ------------------------------------
    def save(self, base: str | None = None) -> None:
        JsonlStore(STORE_NAME, base=base).append({
            "type": "snapshot",
            "at": utcnow(),
            "entries": [asdict(e) for e in self.entries.values()],
        })

    @classmethod
    def load(cls, base: str | None = None) -> "ProbationWatchlist":
        watchlist = cls()
        snapshots = [r for r in JsonlStore(STORE_NAME, base=base).read_all()
                     if r.get("type") == "snapshot"]
        if not snapshots:
            return watchlist
        for raw in snapshots[-1].get("entries", []):
            entry = ProbationEntry(**{k: v for k, v in raw.items()
                                      if k in ProbationEntry.__dataclass_fields__})
            watchlist.entries[entry.node_id] = entry
        return watchlist
