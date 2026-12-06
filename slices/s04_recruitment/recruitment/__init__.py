"""s04_recruitment — SOP tasks 31-40 (Pillar 2 continued).

Discovery health, lead recruitment, collision recruitment, second-degree
budding, cross-platform aliases, quiet decay, loop downranking, clash surge
ranking, flop cooldowns, regional surfacing. Pure Python, $0, public data
only — no network calls anywhere in this slice.
"""

from .aliases import AliasIndex, normalise_handle
from .decay import decay_quiet_creators, is_quiet
from .flops import record_flop, should_check_now, weekly_due
from .loops import apply_loop_downrank, record_loop
from .histories import (
    build_creator_histories,
    build_history_run,
    creator_kind,
    detect_rising,
    parse_published,
    robust_z,
    update_probation_state,
)
from .models import (
    CollisionEvent,
    CreatorHistory,
    DiscoveryHealth,
    FlopRecord,
    HistoryRun,
    LoopRecord,
    MultiPlatformSpike,
    RecruitmentCandidate,
    RecruitmentRun,
    Shock,
)
from .pipeline import RecruitmentEngine, run_histories_stage
from .recruitment import (
    detect_collision,
    is_verified_lead,
    recruit_from_lead,
    recruitment_blocked_reason,
)
from .regional import breakout_velocity, surface_regional_risers
from .second_degree import bud_second_degree
from .surge import rank_clash_risers, surge_ratio
from .turnover import assess_discovery_health, widen_search_terms

__all__ = [
    "AliasIndex",
    "CollisionEvent",
    "CreatorHistory",
    "DiscoveryHealth",
    "FlopRecord",
    "HistoryRun",
    "LoopRecord",
    "MultiPlatformSpike",
    "RecruitmentCandidate",
    "RecruitmentEngine",
    "RecruitmentRun",
    "Shock",
    "assess_discovery_health",
    "apply_loop_downrank",
    "breakout_velocity",
    "bud_second_degree",
    "build_creator_histories",
    "build_history_run",
    "creator_kind",
    "decay_quiet_creators",
    "detect_collision",
    "detect_rising",
    "is_quiet",
    "is_verified_lead",
    "normalise_handle",
    "parse_published",
    "rank_clash_risers",
    "recruit_from_lead",
    "recruitment_blocked_reason",
    "record_flop",
    "record_loop",
    "robust_z",
    "run_histories_stage",
    "should_check_now",
    "surface_regional_risers",
    "surge_ratio",
    "update_probation_state",
    "weekly_due",
    "widen_search_terms",
]
