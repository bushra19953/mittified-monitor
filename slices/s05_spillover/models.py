"""Slice-local dataclasses for s05_spillover (tasks 41-50).

These are NOT core models: the core set (CONTRACT.md) has no spillover /
origin / escalation / comment-signal types, so they live here. Everything is
JSON-serialisable; timestamps are ISO-8601 UTC strings.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class SpilloverEvent:
    """One incident seen jumping between surfaces (task 44)."""
    event_id: str
    entities: list = field(default_factory=list)
    origin_platform: str = ""
    origin_at: str = ""
    surfaces: dict = field(default_factory=dict)  # platform -> first seen at
    first_seen_at: str = ""
    last_seen_at: str = ""
    packet_ids: list = field(default_factory=list)


@dataclass
class TraceResult:
    """Backward trace of a trending story to its earliest spark (task 45)."""
    story_id: str
    spark_packet_id: str = ""
    spark_platform: str = ""
    spark_at: str = ""
    spark_url: str = ""
    confidence: float = 0.0  # 1.0 when the spark is on a known early-break surface
    packet_count: int = 0
    surface_first_breaks: dict = field(default_factory=dict)  # platform -> count


@dataclass
class EscalationAlert:
    """An FIR / court / police item matching a creator story (task 47)."""
    alert_id: str
    entities: list = field(default_factory=list)
    trigger_kind: str = ""  # fir | court | police | news
    trigger_url: str = ""
    trigger_at: str = ""
    level: str = "watch"  # watch | escalated | high_stakes
    reason: str = ""
    created_at: str = ""


@dataclass
class CommentSpike:
    """A sudden spike of an accusation phrase in a comment section (task 49)."""
    phrase: str
    platform: str = ""
    section_url: str = ""
    baseline_rate: float = 0.0
    current_rate: float = 0.0
    ratio: float = 0.0
    current_count: int = 0
    window_start: str = ""
    window_end: str = ""


@dataclass
class OverlapSignal:
    """Parasitic audience overlap: A's fanbase flooding B's comments (task 50)."""
    creator_a: str
    creator_b: str
    shared_commenters: list = field(default_factory=list)
    overlap_ratio: float = 0.0  # |shared| / |commenters on B|
    hostile_ratio: float = 0.0  # share of shared authors' B-comments with hostile markers
    verdict: str = "none"  # none | watch | turf_war


@dataclass
class SurfaceAttention:
    """Polling attention for one surface after first-break analysis (task 48)."""
    platform: str
    first_breaks: int = 0
    first_break_rate: float = 0.0
    poll_interval_min: int = 90
    budget_share: float = 0.0
    reason: str = ""


@dataclass
class PodcastClaim:
    """One unscripted claim pulled from a long-form podcast / media talk (task 46)."""
    claim_id: str
    podcast_url: str = ""
    claim_text: str = ""
    entities: list = field(default_factory=list)
    recorded_at: str = ""
    spillover_expected: bool = False
    spillover_surfaces: list = field(default_factory=list)  # instagram, tiktok, x


@dataclass
class TikTokOriginSignal:
    """One packet flagged as TikTok-origin content (task 43 detector).

    This is triangulation evidence, NOT a TikTok packet: the packet lives
    on another surface (a Short, a Reels repost, an X clip account) and
    carries a TikTok URL or an origin marker in its title/description.
    ``kind`` is "tiktok_url" (a vm/vt/tiktok.com link in the text) or
    "origin_marker" (repost phrasing such as "tiktok pe" / "from tiktok").
    Confidence: URL 0.95; origin phrase 0.9 on a repost surface, 0.8
    elsewhere; bare "#tiktok" token 0.75 and only on a repost surface —
    a bare "tiktok" mention in long-form text is usually the *topic*
    (e.g. "TikTok ban explained"), not the origin, so it never flags
    off-surface. Direct TikTok packets are NOT signals here; they are
    counted by ``tiktok_coverage`` instead.
    """
    packet_id: str
    platform: str = ""
    source_url: str = ""
    kind: str = ""  # tiktok_url | origin_marker
    evidence: str = ""  # the matched URL or marker phrase
    confidence: float = 0.0
    captured_at: str = ""


@dataclass
class TriangulationResult:
    """TikTok blind-spot triangulation for one event (task 43)."""
    event_id: str
    tiktok_direct: bool = False
    corroborations: list = field(default_factory=list)  # [{platform, url, at, similarity}]
    coverage: float = 0.0  # corroborating surfaces / 3 (shorts, reels, x clips)
    verdict: str = "unconfirmed"  # unconfirmed | weak | corroborated


@dataclass
class NewsPair:
    """A creator packet paired with a news / FIR / court / TV packet (task 42)."""
    creator_packet_id: str
    news_packet_id: str
    shared_entities: list = field(default_factory=list)
    time_gap_hours: float = 0.0
    pair_kind: str = ""  # fir | court | police | news | tv


@dataclass
class CorrelatedStory:
    """One story breaking across 2+ surfaces at the same time (tasks 44/57,
    deep layer). A correlated story is a set of packets sharing a roster
    entity whose PUBLISHED timestamps span at most ``window_hours`` and
    which appear on at least ``min_surfaces`` distinct platforms.
    The clock is the published date, not the capture date: on backfill
    data every packet is captured in one sweep, so a capture-time window
    would call any shared entity a "spillover". ``per_surface`` carries
    the evidence per platform (packet ids, counts, earliest published
    time, sample URLs) so triage can verify the correlation without
    re-running the match."""
    story_id: str
    entities: list = field(default_factory=list)
    origin_platform: str = ""
    first_seen_at: str = ""  # earliest published time (ISO-8601 UTC)
    last_seen_at: str = ""   # latest published time in the window
    span_hours: float = 0.0
    window_hours: float = 12.0
    surfaces: dict = field(default_factory=dict)
    # platform -> {"packet_ids": [...], "count": n,
    #              "earliest_at": iso, "sample_urls": [...]}
    packet_ids: list = field(default_factory=list)
    news_pairs: int = 0  # task-42 creator<->news pairs inside the story


def to_dict(obj) -> dict:
    return asdict(obj)
