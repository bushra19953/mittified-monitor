"""Slice s08_scoring — SOP tasks 71–80 (Pillar 4: scoring + clip readiness).

Public surface: scoring, phases, hysteresis, feuds, launch_card,
gemini_batch, clip_prep, evidence. See README.md for the task map.
"""

from .bookmarks import open_bookmarks, resolve_bookmark
from .evidence import flag_missing_evidence, missing_receipt_types
from .feuds import FeudRegistry, feud_fingerprint
from .gemini_batch import (bookmark_item, build_batches, comment_gap_item,
                           transcript_item, write_batch)
from .gemini_export import (
    build_launch_card_record,
    export_admitted_delta,
    khabri_comments_for_story,
    unanswered_gaps,
)
from .gemini_findings import record_gemini_finding
from .hysteresis import AlertHysteresis
from .launch_card import build_launch_card, pick_exhibits
from .phases import apply_to_cluster, current_phase, detect_phases
from .scoring import FrictionSignals, apply_to_lead, run_scoring_stage, score_story
from .clip_prep import (
    apply_plan,
    auto_plan_trim,
    detect_silence,
    plan_trim,
    probe_duration,
    segments_from_silence,
    strip_clutter,
)

__all__ = [
    "AlertHysteresis",
    "FeudRegistry",
    "FrictionSignals",
    "apply_plan",
    "apply_to_cluster",
    "apply_to_lead",
    "auto_plan_trim",
    "bookmark_item",
    "build_batches",
    "build_launch_card",
    "build_launch_card_record",
    "comment_gap_item",
    "current_phase",
    "detect_phases",
    "detect_silence",
    "feud_fingerprint",
    "flag_missing_evidence",
    "missing_receipt_types",
    "open_bookmarks",
    "pick_exhibits",
    "plan_trim",
    "probe_duration",
    "record_gemini_finding",
    "resolve_bookmark",
    "run_scoring_stage",
    "score_story",
    "segments_from_silence",
    "strip_clutter",
    "transcript_item",
    "export_admitted_delta",
    "khabri_comments_for_story",
    "unanswered_gaps",
    "write_batch",
]
