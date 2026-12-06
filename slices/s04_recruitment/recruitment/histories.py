"""Creator histories — phase-2 deep / early-trend work (SOP pillar 2).

Every post/comment/activity a creator leaves in the stored packets becomes
part of that creator's history, with a median/MAD baseline for what is
normal for them (tasks 25-26): posting cadence, surfaces, topics
(hashtags), typical weekly volume. New/unseen names are flagged as rising
candidates when they spike against the roster baseline (tasks 29-30
probation, 31 turnover health, 33 collision recruitment input).

Honest limits, stated in the records themselves, not just here:
- RSS packets carry NO view counts, so there is no view velocity, no
  1st-hour acceleration (task 27) and no comment/share velocity (task 28)
  in this layer. `velocity_available` is False on every history until a
  surface carries view data. `recent_count` / `own_baseline_z` are
  POSTING-ACTIVITY signals (packets per week), never view spikes.
- Probation here is therefore activity-burst probation: a burst is a
  posting burst, not a view-to-subscriber spike. The view-based
  probation watchlist (s03 `probation.py`, tasks 29-30 as written) stays
  the authority the moment view data exists; this layer feeds it rising
  names, it does not replace it.
- News `creator_handle` values are outlets (Dawn, NDTV, ...) or feed
  author artifacts (`none@none.com (Reuters)`), not person-creators.
  They get `creator_kind` "outlet"/"artifact" histories, and are NEVER
  recruited as rising creators. Only `creator_kind == "creator"`
  (YouTube/podcast hosts) can become rising candidates.
- RSS backfill mixes years-old items into one sweep, so a "median gap"
  over the whole span is a feed-mix cadence, not a true upload cadence.
  Histories record `span_days` and `dated_count` so callers can see
  when the baseline rests on backfill.

Pure logic + JSONL persistence only. No network, no logins, no paid
services. Tests use fixtures only.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from mittified_monitor.core.models import GraphNode, from_dict

from .aliases import AliasIndex, candidate_id_for, normalise_handle
from .models import CreatorHistory, HistoryRun, RecruitmentCandidate
from .turnover import assess_discovery_health

# --- thresholds (plain data, retune without touching code) ------------------
MIN_BASELINE_PACKETS = 5   # >= this many packets before a baseline exists
MIN_DATED_PACKETS = 3      # >= this many parseable published dates
RECENT_WINDOW_DAYS = 7     # "recent" burst window, in days
OWN_Z_THRESHOLD = 2.0      # robust z vs own median weekly posts = burst
ROSTER_Z_THRESHOLD = 2.0   # robust z vs roster median recent count = rising
MAD_FLOOR = 1.0            # floor under MAD so a zero spread can't divide
PROBATION_DAYS = 14        # task 29: 14-day probation watchlist
GRADUATION_BURSTS = 2      # task 30: graduate after two independent bursts
BURST_INDEPENDENCE_HOURS = 24.0  # two bursts count only >=24h apart
DEMOTION_STREAK = 5        # task 30: demote after five below-median runs
TOP_HASHTAGS = 5

HASHTAG_RE = re.compile(r"#(\w+)", re.UNICODE)


# --- timestamps ---------------------------------------------------------------
def parse_published(value) -> datetime | None:
    """Parse a packet's published timestamp.

    Accepts ISO-8601 (YouTube/podcast feeds) and RFC-822 (news feeds).
    Naive values are read as UTC. Returns None when unparseable — the
    packet still counts, it just contributes no time signal.
    """
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _coerce_now(now) -> datetime:
    if isinstance(now, datetime):
        return now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    if isinstance(now, str) and now:
        parsed = parse_published(now)
        if parsed is not None:
            return parsed
    return datetime.now(timezone.utc)


# --- robust stats (median/MAD only; mean/std banned, task 26) ----------------
def median(values: list[float]) -> float:
    if not values:
        return 0.0
    return float(statistics.median(values))


def mad(values: list[float], med: float | None = None) -> float:
    if not values:
        return 0.0
    centre = med if med is not None else median(values)
    return float(statistics.median([abs(v - centre) for v in values]))


def robust_z(value: float, med: float, spread: float) -> float:
    """(value - median) / max(MAD, floor): 0 when value equals the median."""
    return (value - med) / max(spread, MAD_FLOOR)


# --- creator identity ---------------------------------------------------------
def creator_kind(platform: str, handle: str) -> str:
    """"artifact" for feed-author junk, "outlet" for newsrooms, else
    "creator". News handles are outlets even when they look like names:
    a newsroom is not a rising creator and must never be recruited."""
    raw = (handle or "").strip()
    lowered = raw.lower()
    if (
        not raw
        or "none@" in lowered
        or lowered.startswith("http://")
        or lowered.startswith("https://")
        or raw.startswith("|")
    ):
        return "artifact"
    if (platform or "").lower() == "news":
        return "outlet"
    return "creator"


def _packet_field(packet, name: str, default=""):
    if isinstance(packet, dict):
        return packet.get(name, default)
    return getattr(packet, name, default)


def _packet_metrics(packet) -> dict:
    metrics = _packet_field(packet, "metrics", {}) or {}
    return metrics if isinstance(metrics, dict) else {}


def canonical_key(
    platform: str,
    handle: str,
    alias_index: AliasIndex | None = None,
) -> str:
    """Canonical creator key: resolved graph node_id when the alias index
    knows the handle (cross-platform identity, task 35), else
    `platform:normalised_handle` so the same handle on two surfaces
    stays two histories until an alias links them."""
    if alias_index is not None:
        resolved = alias_index.resolve(platform, handle)
        if resolved:
            return resolved
    return f"{(platform or '').lower()}:{normalise_handle(handle)}"


# --- probation state machine (activity bursts; see module docstring) ----------
# Task 26 (MAD): a below-median run this many MADs below the creator's own
# median weekly rate is a SEVERE flop and counts double toward demotion.
SEVERE_BELOW_MEDIAN_Z = -2.0


def update_probation_state(prev: CreatorHistory | None, burst: bool,
                           below_median: bool, now: datetime,
                           allow_probation: bool = True,
                           below_median_z: float | None = None) -> dict:
    """Next probation fields for one creator after one run.

    burst: this run saw an independent posting burst.
    below_median: this run the creator posted but below their own median
        weekly rate (one below-median run; five in a row demotes).
    allow_probation: False for creators already in the known roster —
        their bursts are still counted (burst_count/burst_times) but
        they are never (re-)placed on probation: probation is for
        rising names OUTSIDE the roster (task 29).
    below_median_z: robust z-score of this run's posting rate against the
        creator's own median/MAD weekly rate (task 26). A below-median
        run at z <= -2.0 is a severe MAD flop and counts DOUBLE toward
        the 5-streak — so the same median with a tight MAD demotes
        faster than with a wide MAD. None keeps the plain single step.
    Returns the probation_* fields + burst_count/burst_times/
    below_median_streak to store on the history. Pure: inputs untouched.
    """
    state = prev.probation_state if prev else "none"
    burst_count = prev.burst_count if prev else 0
    burst_times = list(prev.burst_times) if prev else []
    streak = prev.below_median_streak if prev else 0
    started = prev.probation_started_at if prev else ""
    expires = prev.probation_expires_at if prev else ""
    now_iso = now.isoformat(timespec="seconds")

    if state == "probation" and expires:
        expiry = parse_published(expires)
        if expiry is not None and now >= expiry:
            state, burst_count, burst_times = "expired", 0, []

    if burst:
        last_burst = parse_published(burst_times[-1]) if burst_times else None
        independent = (
            last_burst is None
            or (now - last_burst).total_seconds() / 3600.0
            >= BURST_INDEPENDENCE_HOURS
        )
        if state in ("none", "expired", "demoted"):
            if allow_probation:
                state, burst_count = "probation", 1
                burst_times = [now_iso]
                started = now_iso
                expires = (now + timedelta(days=PROBATION_DAYS)).isoformat(
                    timespec="seconds")
            elif independent:
                # Known creator: count the burst, never place on probation.
                burst_count += 1
                burst_times.append(now_iso)
        elif state == "probation" and independent:
            burst_count += 1
            burst_times.append(now_iso)
            if burst_count >= GRADUATION_BURSTS:
                state = "graduated"
        streak = 0
    elif below_median:
        step = 1
        if (below_median_z is not None
                and below_median_z <= SEVERE_BELOW_MEDIAN_Z):
            step = 2  # task 26: severe MAD flop counts double
        streak += step
        if state == "probation" and streak >= DEMOTION_STREAK:
            state = "demoted"
    else:
        streak = 0

    return {
        "probation_state": state,
        "burst_count": burst_count,
        "burst_times": burst_times,
        "below_median_streak": streak,
        "probation_started_at": started,
        "probation_expires_at": expires,
    }


# --- history building ---------------------------------------------------------
def _weekly_buckets(dated: list[datetime], now: datetime) -> list[int]:
    """Counts per 7-day bucket from first post to now, oldest first.

    Buckets are anchored at `now` so the most recent bucket is always
    the burst window; empty buckets before the first post are excluded.
    """
    if not dated:
        return []
    first = min(dated)
    total_days = max((now - first).days, 0)
    n_buckets = total_days // RECENT_WINDOW_DAYS + 1
    buckets = [0] * n_buckets
    for dt in dated:
        age_days = max((now - dt).days, 0)
        idx = n_buckets - 1 - (age_days // RECENT_WINDOW_DAYS)
        if 0 <= idx < n_buckets:
            buckets[idx] += 1
    return buckets


def build_creator_histories(
    packets,
    nodes=None,
    now=None,
    previous: dict[str, CreatorHistory] | None = None,
    window_days: int = RECENT_WINDOW_DAYS,
) -> tuple[list[CreatorHistory], dict]:
    """Build one CreatorHistory per canonical creator from stored packets.

    `packets`: AssetPacket objects or plain dicts (same fields).
    `nodes`: GraphNode objects/dicts for alias resolution + the known
    roster (creators already in the graph are NOT "unseen").
    `previous`: creator_key -> last saved CreatorHistory, so probation
    state survives across runs (append-only store, latest row wins).
    Returns (histories, roster) where roster carries the roster-wide
    recent-count median/MAD the rising check is measured against.
    """
    moment = _coerce_now(now)
    alias_index = AliasIndex()
    known_keys: set[str] = set()
    for node in nodes or []:
        if isinstance(node, dict):
            node = from_dict(GraphNode, node)
        alias_index.register(node)
        known_keys.add(node.node_id)
        known_keys.add(normalise_handle(node.canonical_name))
        for handle in (node.aliases or {}).values():
            known_keys.add(normalise_handle(handle))

    grouped: dict[str, dict] = defaultdict(
        lambda: {"handle": "", "platforms": set(), "kinds": set(),
                 "dated": [], "packets": 0, "unparseable": 0,
                 "hashtags": Counter(), "recent": 0})
    for packet in packets:
        handle = str(_packet_field(packet, "creator_handle", "") or "")
        platform = str(_packet_field(packet, "platform", "") or "")
        key = canonical_key(platform, handle, alias_index)
        bucket = grouped[key]
        bucket["handle"] = bucket["handle"] or handle
        bucket["platforms"].add(platform.lower())
        bucket["kinds"].add(creator_kind(platform, handle))
        bucket["packets"] += 1
        published = parse_published(_packet_metrics(packet).get("published"))
        if published is None:
            bucket["unparseable"] += 1
        else:
            bucket["dated"].append(published)
            if 0 <= (moment - published).days <= window_days:
                bucket["recent"] += 1
        text = str(_packet_field(packet, "text", "") or "")
        for tag in HASHTAG_RE.findall(text):
            bucket["hashtags"][tag.lower()] += 1

    # Roster baseline: median/MAD of recent counts across CREATOR-kind
    # histories only — outlets/artifacts must not set the creator bar.
    creator_recent = [
        b["recent"] for b in grouped.values() if "creator" in b["kinds"]
    ]
    roster_median = median([float(v) for v in creator_recent])
    roster_mad = mad([float(v) for v in creator_recent], roster_median)
    roster = {
        "median_recent": roster_median,
        "mad_recent": roster_mad,
        "creator_count": len(creator_recent),
    }

    histories: list[CreatorHistory] = []
    for key, bucket in grouped.items():
        dated = sorted(bucket["dated"])
        gaps = [
            (b - a).total_seconds() / 86400.0
            for a, b in zip(dated, dated[1:])
        ]
        weekly = _weekly_buckets(dated, moment)
        weekly_med = median([float(v) for v in weekly])
        weekly_mad = mad([float(v) for v in weekly], weekly_med)
        kind = (
            "creator" if "creator" in bucket["kinds"]
            else "outlet" if "outlet" in bucket["kinds"] else "artifact"
        )
        own_z = robust_z(float(bucket["recent"]), weekly_med, weekly_mad)
        roster_z = robust_z(float(bucket["recent"]), roster_median, roster_mad)
        burst = kind == "creator" and own_z >= OWN_Z_THRESHOLD
        below_median = (
            bucket["recent"] > 0 and float(bucket["recent"]) < weekly_med
        )
        baselined = (
            bucket["packets"] >= MIN_BASELINE_PACKETS
            and len(dated) >= MIN_DATED_PACKETS
        )
        if baselined:
            baseline_status, baseline_reason = "baselined", ""
        elif bucket["packets"] < MIN_BASELINE_PACKETS:
            baseline_status = "thin"
            baseline_reason = (
                f"only {bucket['packets']} packet(s); "
                f"need {MIN_BASELINE_PACKETS} for a baseline"
            )
        else:
            baseline_status = "thin"
            baseline_reason = (
                f"only {len(dated)} dated packet(s); "
                f"need {MIN_DATED_PACKETS} for a baseline"
            )
        prev = (previous or {}).get(key)
        # Probation is for rising names outside the known roster (task 29):
        # a creator already in the graph never (re-)enters probation for
        # bursting, their burst is just counted on the history.
        allow_probation = (
            kind == "creator"
            and key not in known_keys
            and normalise_handle(bucket["handle"]) not in known_keys
        )
        probation = update_probation_state(
            prev, burst, below_median, moment,
            allow_probation=allow_probation,
            below_median_z=own_z if below_median else None)
        span = (
            (dated[-1] - dated[0]).total_seconds() / 86400.0
            if len(dated) >= 2 else 0.0
        )
        histories.append(CreatorHistory(
            creator_key=key,
            display_handle=bucket["handle"],
            platforms=sorted(bucket["platforms"]),
            creator_kind=kind,
            packet_count=bucket["packets"],
            dated_count=len(dated),
            unparseable_dates=bucket["unparseable"],
            first_published_at=(
                dated[0].isoformat(timespec="seconds") if dated else ""),
            last_published_at=(
                dated[-1].isoformat(timespec="seconds") if dated else ""),
            span_days=round(span, 2),
            median_gap_days=(
                round(median(gaps), 2) if gaps else None),
            mad_gap_days=(
                round(mad(gaps, median(gaps)), 2) if gaps else None),
            median_weekly_posts=round(weekly_med, 2),
            mad_weekly_posts=round(weekly_mad, 2),
            top_hashtags=[[t, c] for t, c in
                          bucket["hashtags"].most_common(TOP_HASHTAGS)],
            recent_window_days=window_days,
            recent_count=bucket["recent"],
            own_baseline_z=round(own_z, 2),
            roster_baseline_z=round(roster_z, 2),
            burst=burst,
            velocity_available=False,
            velocity_reason="no_view_data_in_feed",
            baseline_status=baseline_status,
            baseline_reason=baseline_reason,
            probation_state=probation["probation_state"],
            burst_count=probation["burst_count"],
            burst_times=probation["burst_times"],
            below_median_streak=probation["below_median_streak"],
            probation_started_at=probation["probation_started_at"],
            probation_expires_at=probation["probation_expires_at"],
            last_updated_at=moment.isoformat(timespec="seconds"),
        ))

    histories.sort(key=lambda h: (-h.recent_count, -h.packet_count))
    return histories, roster


def detect_rising(
    histories: list[CreatorHistory],
    known_keys: set[str],
    now=None,
    previous: dict[str, CreatorHistory] | None = None,
) -> list[RecruitmentCandidate]:
    """Rising candidates: creator-kind histories NOT in the known roster
    whose recent posting volume spikes against the roster baseline
    (roster robust z >= threshold). Known creators bursting against
    their OWN baseline are flagged on their history (`burst=True`) but
    are not recruited — they are already tracked. Outlets and artifacts
    are never recruited. Creators already on probation or graduated
    (per `previous`, the state BEFORE this run) are not re-recruited.
    Returns RecruitmentCandidates with source="history_burst",
    role="riser", state="probation"."""
    moment = _coerce_now(now)
    out: list[RecruitmentCandidate] = []
    for history in histories:
        if history.creator_kind != "creator":
            continue
        key = history.creator_key
        known = (
            key in known_keys
            or normalise_handle(history.display_handle) in known_keys
        )
        if known:
            continue
        prev = (previous or {}).get(key)
        if prev is not None and prev.probation_state in ("probation", "graduated"):
            continue
        if history.roster_baseline_z < ROSTER_Z_THRESHOLD:
            continue
        if history.recent_count < 1:
            continue
        out.append(RecruitmentCandidate(
            candidate_id=candidate_id_for(history.display_handle),
            handle=normalise_handle(history.display_handle),
            canonical_name=history.display_handle,
            source="history_burst",
            role="riser",
            state="probation",
            velocity=history.roster_baseline_z,
            evidence=(
                f"{history.recent_count} packets in last "
                f"{history.recent_window_days}d vs roster median "
                f"(robust z {history.roster_baseline_z}); "
                f"own-baseline z {history.own_baseline_z}; "
                f"history {history.packet_count} packets, "
                f"baseline {history.baseline_status}"
            ),
            discovered_at=moment.isoformat(timespec="seconds"),
        ))
    out.sort(key=lambda c: -c.velocity)
    return out


def daily_creator_sets(packets) -> list[set]:
    """Daily active-creator sets by CAPTURE date, oldest first, for the
    task-31 turnover check. One set per capture day present in the data."""
    by_day: dict[str, set] = defaultdict(set)
    for packet in packets:
        captured = parse_published(_packet_field(packet, "captured_at", ""))
        if captured is None:
            continue
        key = canonical_key(
            str(_packet_field(packet, "platform", "") or ""),
            str(_packet_field(packet, "creator_handle", "") or ""),
        )
        by_day[captured.date().isoformat()].add(key)
    return [by_day[day] for day in sorted(by_day)]


def build_history_run(
    packets,
    nodes=None,
    now=None,
    previous: dict[str, CreatorHistory] | None = None,
    base_terms: list[str] | None = None,
) -> HistoryRun:
    """One full history pass: histories + rising candidates + turnover
    health (task 31). `previous` carries probation state forward."""
    moment = _coerce_now(now)
    histories, roster = build_creator_histories(
        packets, nodes=nodes, now=moment, previous=previous)
    known_keys: set[str] = set()
    for node in nodes or []:
        if isinstance(node, dict):
            if node.get("node_id"):
                known_keys.add(node["node_id"])
            if node.get("canonical_name"):
                known_keys.add(normalise_handle(node["canonical_name"]))
            for handle in (node.get("aliases") or {}).values():
                known_keys.add(normalise_handle(handle))
        else:
            known_keys.add(node.node_id)
            known_keys.add(normalise_handle(node.canonical_name))
            for handle in (node.aliases or {}).values():
                known_keys.add(normalise_handle(handle))
    rising = detect_rising(histories, known_keys, now=moment, previous=previous)
    daily_sets = daily_creator_sets(packets)
    health = assess_discovery_health(daily_sets, list(base_terms or []))
    baselined = sum(1 for h in histories if h.baseline_status == "baselined")
    bursts = [h.display_handle for h in histories if h.burst]
    notes: list[str] = []
    notes.append(
        f"{len(histories)} creator histories from {sum(h.packet_count for h in histories)} "
        f"packets; {baselined} baselined, {len(histories) - baselined} thin; "
        f"roster recent-count median {roster['median_recent']:.1f} "
        f"(MAD {roster['mad_recent']:.1f}) over {roster['creator_count']} creators."
    )
    if len(daily_sets) < 7:
        notes.append(
            f"Turnover not assessable: only {len(daily_sets)} capture day(s) "
            f"in the data; task 31 needs a 7-day window. "
            f"Reported turnover {health.turnover:.2f} is a single-window "
            f"placeholder, not a health verdict."
        )
    if rising:
        notes.append(f"{len(rising)} rising candidate(s) on probation.")
    if bursts:
        notes.append(
            f"{len(bursts)} known creator(s) bursting vs their own baseline: "
            + ", ".join(bursts) + ".")
    notes.append(
        "View velocity unavailable on every history: RSS feeds carry no "
        "view counts (velocity_reason=no_view_data_in_feed).")
    return HistoryRun(
        run_at=moment.isoformat(timespec="seconds"),
        histories=histories,
        rising=rising,
        health=health,
        capture_days=len(daily_sets),
        baselined_count=baselined,
        thin_count=len(histories) - baselined,
        burst_handles=bursts,
        notes=notes,
    )
