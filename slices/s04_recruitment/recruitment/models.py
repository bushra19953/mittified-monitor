"""Slice-local dataclasses for s04_recruitment (SOP tasks 31-40).

Core models (core/models.py) lack recruitment-specific fields, so these live
here per CONTRACT.md — do not edit core. All timestamps are ISO-8601 UTC
strings. All handles in tests/fixtures are fictional.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RecruitmentCandidate:
    """A creator recruited into the candidate pool (tasks 32-34, 38, 40)."""

    candidate_id: str
    handle: str
    canonical_name: str = ""
    source: str = ""  # verified_lead | collision | second_degree | regional
    role: str = ""  # editor | podcast_guest | co_host | rival_responder |
    # tagged | mentioned | collision_target | riser | ""
    state: str = "candidate"  # candidate | probation | active | rejected
    evidence_url: str = ""
    evidence: str = ""
    priority: str = "normal"  # normal | urgent
    subscribers: int = 0
    surge_ratio: float = 0.0
    velocity: float = 0.0
    niche: str = ""  # gaming | music | podcasts | lifestyle | local_news | ...
    region: str = ""  # PK | IN | PK/IN | ""
    discovered_at: str = ""
    relation_path: list = field(default_factory=list)  # node ids (2nd-degree)
    degree: int = 0  # 1 or 2 for second-degree buds, else 0
    blocked_reason: str = ""


@dataclass
class DiscoveryHealth:
    """Task 31 — discovery-health report for one window."""

    window_days: int
    turnover: float  # 0..1, Jaccard distance first-day vs last-day active set
    dominated: bool  # same 10-20 handles on top every day of the window
    dominant_handles: list = field(default_factory=list)
    widened_terms: list = field(default_factory=list)
    recommendation: str = ""


@dataclass
class CollisionEvent:
    """Task 33 — an unknown/small creator clashing with a big name."""

    small_handle: str
    big_handle: str
    kind: str  # callout | podcast_clip | legal_notice
    evidence_url: str = ""
    detected_at: str = ""


@dataclass
class Shock:
    """Task 37 — a fresh shock that mutates a recycled loop."""

    kind: str  # fir | leaked_receipt | rising_challenger | legal_notice |
    # new_receipt
    entity_ids: list = field(default_factory=list)
    detected_at: str = ""
    evidence_url: str = ""


@dataclass
class LoopRecord:
    """Task 37 — a recurring feud/story loop between an entity pair."""

    pair: frozenset  # two node_ids
    loop_count: int = 0
    last_shock_at: str = ""
    rank_multiplier: float = 1.0
    status: str = "active"  # active | downranked | mutated


@dataclass
class MultiPlatformSpike:
    """Task 39 — a spike on >=2 surfaces; `verified` must come from the
    corroboration gate (s07), this slice only consumes the flag."""

    node_id: str
    surfaces: list = field(default_factory=list)
    verified: bool = False
    detected_at: str = ""


@dataclass
class FlopRecord:
    """Task 39 — an entity tied to a past Mittified flop, on weekly checks."""

    node_id: str
    flop_lead_id: str = ""
    flop_at: str = ""
    last_check_at: str = ""
    cooldown_days: int = 7


@dataclass
class CreatorHistory:
    """One creator's posting history + baseline (phase-2 histories).

    Built from stored AssetPackets only — never from invented data.
    Baselines are median/MAD (SOP tasks 25-26), never mean/std. View
    velocity is NOT available from RSS feeds: `velocity_available` is
    False and `velocity_reason` names why, until a surface carries view
    counts. `recent_count` / `own_baseline_z` are posting-activity
    signals (packets per week), not view spikes — callers must not
    present them as view velocity.
    """

    creator_key: str
    display_handle: str
    platforms: list = field(default_factory=list)
    creator_kind: str = "creator"  # creator | outlet | artifact
    packet_count: int = 0
    dated_count: int = 0
    unparseable_dates: int = 0
    first_published_at: str = ""
    last_published_at: str = ""
    span_days: float = 0.0
    median_gap_days: float | None = None
    mad_gap_days: float | None = None
    median_weekly_posts: float = 0.0
    mad_weekly_posts: float = 0.0
    top_hashtags: list = field(default_factory=list)  # [tag, count] pairs
    recent_window_days: int = 7
    recent_count: int = 0
    own_baseline_z: float = 0.0
    roster_baseline_z: float = 0.0
    burst: bool = False
    velocity_available: bool = False
    velocity_reason: str = "no_view_data_in_feed"
    baseline_status: str = "thin"  # baselined | thin
    baseline_reason: str = ""
    probation_state: str = "none"  # none | probation | graduated | demoted | expired
    burst_count: int = 0
    burst_times: list = field(default_factory=list)
    below_median_streak: int = 0
    probation_started_at: str = ""
    probation_expires_at: str = ""
    last_updated_at: str = ""
    blocked_reason: str = ""


@dataclass
class HistoryRun:
    """One history-builder run report (phase-2 histories)."""

    run_at: str = ""
    histories: list = field(default_factory=list)  # CreatorHistory
    rising: list = field(default_factory=list)  # RecruitmentCandidate
    health: DiscoveryHealth | None = None
    capture_days: int = 0
    baselined_count: int = 0
    thin_count: int = 0
    burst_handles: list = field(default_factory=list)
    notes: list = field(default_factory=list)


@dataclass
class RecruitmentRun:
    """One pipeline run report (all tasks 31-40 wired together)."""

    run_at: str = ""
    recruited: list = field(default_factory=list)  # RecruitmentCandidate
    decayed: list = field(default_factory=list)  # (node_id, old, new)
    downranked_loops: list = field(default_factory=list)  # LoopRecord
    surfaced_regional: list = field(default_factory=list)  # candidates
    health: DiscoveryHealth | None = None
    notes: list = field(default_factory=list)
